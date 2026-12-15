# chris-gauth-tui

Linux에서 gcloud 인증이 풀렸을 때 `gauth fix` 한 번으로 사용자 인증과 ADC(Application Default Credentials)를 함께 복구합니다. `gauth`를 인자 없이 실행하면 TUI가 열리고, 계정과 프로젝트, quota project, gcloud configuration을 한 화면에서 바꿀 수 있습니다.

![gauth 동작 개요. gauth fix가 상태 읽기, 계획 세우기, 로그인과 quota 설정을 정상이 될 때까지 반복합니다.](docs/images/gauth-overview.jpg)

## 무엇이 달라지나

지금까지는 인증이 풀릴 때마다 명령 세 개를 차례로 실행했습니다. 로그인 명령은 실행할 때마다 URL을 복사하고 코드를 붙여 넣어야 합니다.

```sh
gcloud auth login --no-launch-browser
gcloud auth application-default login --no-launch-browser
gcloud auth application-default set-quota-project <PROJECT_ID>
```

`gauth`를 쓰면 명령 하나로 끝납니다. 로그인은 브라우저에서 한 번만 하면 되고, 나머지는 `gauth`가 처리합니다. WSL과 데스크톱 Linux에서는 브라우저가 자동으로 열립니다.

```sh
gauth fix
```

## 요구 사항

- Linux와 [Google Cloud CLI](https://cloud.google.com/sdk/docs/install)
- [uv](https://docs.astral.sh/uv/getting-started/installation/)

gLinux를 포함한 일반 Linux와 WSL에서 동작합니다. 환경에 따라 로그인 방식만 다릅니다.

| 환경 | 로그인 방식 |
|---|---|
| 데스크톱 Linux (gLinux 포함) | gcloud가 로컬 브라우저를 엽니다. |
| WSL2와 WSLg | `gauth`가 Windows 브라우저를 엽니다. |
| SSH 접속 (원격 터미널) | `gauth`가 코드 붙여넣기 방식으로 로그인합니다. 자세한 방법은 [원격 터미널에서 로그인](#원격-터미널에서-로그인)에 있습니다. |

## 설치

```sh
uv tool install git+https://github.com/cpuz158/chris-gauth-tui
```

최신 버전으로 올리려면 다음 명령을 실행합니다.

```sh
uv tool upgrade chris-gauth-tui
```

## 사용법

### 인증 복구

```sh
gauth fix
```

`gauth fix`는 현재 상태를 읽고 필요한 단계만 실행합니다.

1. 사용자 인증이나 ADC가 만료됐으면 `gcloud auth login --update-adc --force <현재 계정>`을 실행합니다. 브라우저에서 계정을 고릅니다. 코드 붙여넣기 방식이면 명령 끝에 `--no-launch-browser`가 붙습니다.
2. ADC quota project가 활성 프로젝트와 다르면 `gcloud auth application-default set-quota-project <프로젝트>`를 실행합니다.
3. 상태를 다시 읽습니다. 남은 문제가 없으면 `정상`을 출력하고 끝납니다.

인증에 문제가 없을 때 실행하면 아무것도 바꾸지 않고 `정상`만 출력합니다.

### 원격 터미널에서 로그인

SSH로 접속한 터미널에서는 원격 머신에 브라우저를 띄워도 볼 수 없습니다. 이때는 URL을 열고 코드를 붙여 넣는 방식으로 로그인합니다.

`gauth`는 `SSH_CONNECTION`이나 `SSH_TTY` 환경 변수가 있으면 이 방식을 자동으로 고릅니다. X11 포워딩으로 `DISPLAY`가 설정되어 있어도 마찬가지입니다.

1. `gauth fix`를 실행합니다.
2. 터미널에 출력된 `https://accounts.google.com/...` URL을 로컬 브라우저에서 엽니다.
3. 계정을 고르고 로그인을 마칩니다.
4. 브라우저에 표시된 인증 코드를 복사합니다.
5. 터미널의 `Once finished, enter the verification code provided in your browser:` 뒤에 코드를 붙여 넣고 Enter를 누릅니다.

자동 선택과 다른 방식을 쓰려면 옵션을 붙입니다.

```sh
gauth fix --no-launch-browser   # 코드 붙여넣기 방식
gauth fix --launch-browser      # 브라우저 방식
gauth --no-launch-browser       # TUI도 같은 옵션을 받습니다
```

TUI에서는 `l`을 눌러 방식을 바꿉니다. 현재 방식은 상태 창의 `login` 줄에 표시됩니다.

### 상태 확인

```sh
gauth status
```

```text
config    default
account   me@example.com  (ok)
ADC       me@example.com  (ok)
project   my-project
quota     CLI: -   ADC: my-project
```

문제가 있으면 `!`로 시작하는 줄이 붙습니다. 종료 코드는 고칠 것이 없으면 `0`, 있으면 `1`입니다. 스크립트에서 `gauth status >/dev/null || gauth fix`처럼 쓸 수 있습니다.

### TUI

```sh
gauth
```

| 키 | 동작 |
|---|---|
| `f` | 인증 복구. 실행할 명령을 먼저 보여 주고, Enter를 누르면 실행합니다. |
| `p` | 프로젝트 바꾸기. 같은 프로젝트로 ADC quota project도 함께 바꿉니다. |
| `b` | quota project 바꾸기. ADC, gcloud CLI(`billing/quota_project`), 또는 둘 다 고릅니다. |
| `a` | 계정 바꾸기, 또는 새 계정으로 로그인하기 |
| `c` | gcloud configuration 바꾸기 |
| `l` | 로그인 방식 바꾸기. 브라우저와 코드 붙여넣기를 오갑니다. |
| `r` | 상태 새로고침 |
| `q` | 종료 |

목록 화면에서는 글자를 입력해 검색하고, 위아래 화살표로 고른 다음 Enter를 누릅니다. Esc를 누르면 취소합니다.

모든 변경은 실행 전에 확인 창에서 실제 gcloud 명령을 보여 줍니다.

### 테마

1. TUI에서 `Ctrl+P`를 눌러 명령 팔레트를 엽니다.
2. `theme`을 입력하고 **Theme** 항목을 고릅니다.
3. 목록에서 테마를 고릅니다.

고른 테마는 `~/.config/gauth/config.json`에 저장되고, 다음 실행부터 그 테마로 열립니다. `XDG_CONFIG_HOME`이 설정되어 있으면 `$XDG_CONFIG_HOME/gauth/config.json`을 씁니다. 파일을 지우면 기본 테마로 돌아갑니다.

## 알아 둘 점

- ADC는 configuration마다 따로 있지 않습니다. 파일 하나(`~/.config/gcloud/application_default_credentials.json`)를 모든 configuration이 같이 씁니다. 계정이나 configuration을 바꾼 뒤 TUI에 ADC 문제가 보이면 `f`를 누릅니다.
- `gcloud auth login --update-adc`를 실행하면 ADC quota project가 지워집니다. `gauth fix`는 로그인한 뒤 quota project를 다시 설정합니다.
- 만료 판정에는 `gcloud auth print-access-token`의 결과를 씁니다. 캐시된 access token이 남아 있으면 최대 1시간 동안 재인증이 필요한 상태가 `ok`로 보일 수 있습니다.
- `--update-adc`로 만든 ADC에는 gcloud 기본 scope가 들어갑니다. Drive나 Sheets scope가 필요하면 `gcloud auth application-default login --scopes=...`를 따로 실행해야 합니다.

동작 원리와 설계 이유는 [동작 방식 문서](docs/how-it-works.md)에 있습니다.

## 개발

```sh
git clone git@github.com:cpuz158/chris-gauth-tui.git
cd chris-gauth-tui
uv run pytest
uv run gauth status
```
