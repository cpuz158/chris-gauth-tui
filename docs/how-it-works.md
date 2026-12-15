# 동작 방식

이 문서는 `gauth`가 왜 이렇게 동작하는지 설명합니다. 설치와 사용법은 [README](../README.md)에 있습니다.

## 인증이 자주 풀리는 이유

Google Workspace나 Cloud Identity 조직은 "Google Cloud 세션 제어"로 재인증 주기를 정합니다. 주기가 지나면 refresh token이 남아 있어도 gcloud가 `Reauthentication required` 같은 오류를 냅니다. 관리자 권한이 있으면 Admin console의 **보안 > 액세스 및 데이터 제어 > Google Cloud 세션 제어**에서 주기를 늘릴 수 있습니다. 주기를 바꿀 수 없다면 `gauth`로 복구 비용을 줄입니다.

## 로그인을 한 번으로 줄이는 방법

`gcloud auth login --update-adc`는 사용자 인증을 받으면서 같은 자격 증명을 ADC 파일에도 씁니다. 그래서 `gcloud auth application-default login`을 따로 실행할 필요가 없습니다.

`gauth`는 이 명령에 `--force`를 붙입니다. 계정을 지정한 `gcloud auth login`은 그 계정의 자격 증명이 유효해 보이면 브라우저를 열지 않고 저장된 자격 증명을 다시 씁니다. 캐시된 access token이 남아 있으면 refresh token이 재인증을 기다리는 상태여도 유효해 보입니다. 그러면 gcloud는 재인증이 필요한 그 refresh token을 ADC 파일에 그대로 복사하고, ADC는 계속 실패합니다. `--force`를 붙이면 gcloud가 항상 브라우저 로그인을 다시 진행합니다.

## 환경별 브라우저 로그인

gcloud는 두 조건이 맞으면 브라우저를 직접 엽니다.

- `DISPLAY`, `WAYLAND_DISPLAY`, `MIR_SOCKET` 중 하나가 설정되어 있습니다.
- Python의 `webbrowser.get()`이 브라우저를 찾습니다. `webbrowser`는 `BROWSER` 환경 변수를 읽습니다.

로그인을 마치면 브라우저가 `http://localhost:8085/`로 돌아오고, 같은 머신에서 기다리는 gcloud가 인증 코드를 받습니다.

### 데스크톱 Linux

gLinux 데스크톱이나 CRD로 접속한 Cloudtop에는 `DISPLAY`가 있습니다. gcloud가 `xdg-open`으로 로컬 브라우저를 엽니다. `gauth`는 아무것도 바꾸지 않습니다.

### WSL

WSLg가 `DISPLAY`를 설정하지만, WSL 안에는 브라우저가 없습니다. `gauth`는 `/proc/sys/fs/binfmt_misc/WSLInterop` 파일로 WSL을 알아내고, 로그인 단계에서만 `BROWSER`를 `~/.local/share/gauth/win-browser`로 설정합니다. 이 스크립트는 `powershell.exe Start-Process`로 URL을 Windows 기본 브라우저에 넘깁니다. 브라우저가 `localhost:8085`로 돌아오면 WSL2의 localhost 포워딩이 요청을 WSL 안의 gcloud에 전달합니다.

### SSH 접속

SSH 세션에서는 브라우저를 원격 머신에 띄워도 사용자가 볼 수 없습니다. gcloud는 `DISPLAY`가 없으면 스스로 URL과 코드 방식으로 바꾸지만 (`googlecloudsdk/api_lib/auth/util.py`), X11 포워딩이나 원격 데스크톱 때문에 `DISPLAY`가 남아 있으면 원격 머신에서 브라우저를 열려고 합니다.

그래서 `gauth`는 `DISPLAY` 대신 `SSH_CONNECTION`과 `SSH_TTY`로 원격 세션을 판단합니다. 둘 중 하나가 있으면 로그인 명령에 `--no-launch-browser`를 붙입니다. 이 옵션이 있으면 gcloud는 `DISPLAY`와 상관없이 URL을 출력하고 코드를 기다립니다. 이 모드에서는 WSL용 `BROWSER` 설정도 하지 않습니다.

gcloud의 `--no-browser`는 이름이 비슷하지만 다른 흐름입니다. 브라우저가 있는 다른 머신에도 gcloud가 설치되어 있어야 합니다. `gauth`는 이 옵션을 쓰지 않습니다.

SSH로 접속했다가 분리한 tmux 세션처럼 환경 변수가 맞지 않는 경우에는 `--no-launch-browser`나 `--launch-browser` 옵션, 또는 TUI의 `l` 키로 방식을 직접 고릅니다.

## 상태 모델

`gauth`는 실행할 때마다 gcloud에서 상태를 읽어 `AuthState` 하나로 만듭니다. 나머지 로직은 이 값만 보고 판단합니다.

| 필드 | 출처 |
|---|---|
| `config`, `configs` | `gcloud config configurations list` |
| `account`, `project`, `cli_quota_project` | `gcloud config list` |
| `accounts` | `gcloud auth list` |
| `user_health` | `gcloud auth print-access-token`의 종료 코드와 stderr |
| `adc.health` | `gcloud auth application-default print-access-token` |
| `adc.account` | ADC access token으로 조회한 `tokeninfo`의 email |
| `adc.quota_project` | ADC 파일의 `quota_project_id` |

ADC 파일의 `account` 필드는 비어 있을 때가 많습니다. 그래서 `gauth`는 토큰으로 email을 조회해 ADC 계정을 알아냅니다.

quota project는 두 곳에 있습니다. gcloud CLI는 `billing/quota_project` 설정을 쓰고, 클라이언트 라이브러리는 ADC 파일의 `quota_project_id`를 씁니다. TUI는 두 값을 따로 보여 줍니다.

## 복구 루프

`plan_fix(state)`는 상태를 받아 실행할 단계 목록을 돌려주는 순수 함수입니다. gcloud를 호출하지 않으므로 테스트에서 상태를 만들어 넣어 검사할 수 있습니다.

`gauth fix`는 다음 순서를 최대 4번 반복합니다.

1. 상태를 읽습니다.
2. `plan_fix`로 단계를 계산합니다. 단계가 없으면 끝냅니다.
3. 단계를 실행합니다.

로그인 단계는 ADC quota project를 지웁니다. 루프가 다음 반복에서 상태를 다시 읽고 quota 단계를 계산하므로, 이 부작용을 코드에 따로 적어 둘 필요가 없습니다. 로그인 도중 브라우저를 닫아도 다음 실행은 남은 단계부터 다시 계산합니다. 같은 단계가 두 번 계획되면 진전이 없다고 보고 멈춥니다.

## 코드 구조

- `src/gauth/core.py`에는 상태 모델, 계획 함수, gcloud 호출, `fix`와 `status` 명령이 있습니다. Textual을 가져오지 않습니다.
- `src/gauth/tui.py`에는 Textual 화면이 있습니다. 로그인처럼 터미널 입력이 필요한 단계는 `App.suspend()`로 터미널을 gcloud에 넘긴 뒤 실행합니다.
- `tests/test_plan.py`는 상태를 입력해 `plan_fix`와 `plan_switch_project`가 돌려주는 명령을 검사합니다.
