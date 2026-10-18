# Keycloak on Docker

PostgreSQLをバックエンドDBとしたKeycloakと、Apache `mod_auth_openidc` をOIDCクライアント（RP）とするリバースプロキシ方式のダミーアプリのDocker Compose構成。

設計の詳細は [docs/external-design.md](docs/external-design.md)（外部設計書）を参照。ブラウザで読む場合は HTML 版 [docs/external-design.html](docs/external-design.html) を開いてください（Markdown が原本です。更新後は `python3 docs/build-html.py` で再生成します）。

## 構成

- `apache`: `debian:trixie-slim` + Apache 2.4 + `mod_auth_openidc` 2.4.17（公開エントリポイント。ポート80はHTTPSへリダイレクト、ポート443でTLS終端。`/app/protected/` をOIDCで保護）
- `keycloak`: `quay.io/keycloak/keycloak:26.8.1`（本番モード `start --import-realm` で起動、Apache経由でのみアクセス）
- `keycloak-init`: 起動のたびに管理コンソールの日本語化（masterレルムのロケール設定）と、demoレルムの「同じ認証器での登録を回避する」を適用して終了するワンショットコンテナ（`keycloak/init/configure.sh`）
- `dummy-app`: Python製のダミーアプリ（Keycloakのログイン画面をiframe内に表示。マイページでパスキーを登録・削除）
- `postgres`: `postgres:16-alpine`

```
client -> apache(:443) -+- /app/protected/* -> mod_auth_openidc -> dummy-app(:8000)
                        +- /app/*                              -> dummy-app(:8000)
                        +- /auth/*                             -> keycloak(:8080) -> postgres
                        +- /                                   -> /app/ へリダイレクト
```

Keycloakは `/auth` 配下（`KC_HTTP_RELATIVE_PATH=/auth`）で公開しています。管理コンソールは `/auth/admin/` からのみアクセスでき、`/admin` や `/realms` は404になります。

Keycloakとダミーアプリは同一オリジン（`https://example.com`）で公開しているため、Keycloakのセキュリティヘッダー（`X-Frame-Options: SAMEORIGIN`）を緩めずにiframe表示できます。

## 使い方

1. 環境変数を設定する

   ```bash
   cp .env.example .env
   # .env を編集してパスワード等を変更
   ```

2. `example.com` を自分のマシンに向ける

   ブラウザを動かすOSのhostsファイルに追記します（WSL上のDockerをWindowsのブラウザから使う場合は `C:\Windows\System32\drivers\etc\hosts`、Linux/macOSは `/etc/hosts`）。

   ```
   127.0.0.1 example.com
   ```

3. TLS証明書を作成し、ブラウザに信頼させる

   パスキー（WebAuthn）は証明書エラーのあるページでは使えないため、`example.com` 専用のローカルCAとサーバー証明書を作成します（`apache/certs/` に出力、`.gitignore` 対象）。

   ```bash
   ./apache/gen-certs.sh
   ```

   作成された `apache/certs/ca.crt` を、ブラウザを動かすOSの「信頼されたルート証明機関」に登録します。WSL + Windowsのブラウザの場合はPowerShellで以下を実行します（確認ダイアログで「はい」）。

   ```powershell
   certutil -user -addstore Root \\wsl$\<ディストリ名>\home\<ユーザー>\claude-code-playground\apache\certs\ca.crt
   ```

   このCAは名前制約により `example.com` 以外の証明書を発行できません。Firefoxは独自の証明書ストアを使うため、設定の「証明書を表示」→「認証局証明書」からインポートしてください。

4. 起動する

   ```bash
   docker compose up -d
   ```

5. 管理コンソールにアクセスする

   https://example.com/auth/

   管理コンソールは日本語で表示されます（masterレルムの対応ロケールを日本語のみに設定）。http://example.com はhttpsへ自動リダイレクトされます。Keycloakのポート8080はコンテナ間通信のみで外部には公開されません。

   ログイン情報は `.env` の `KEYCLOAK_ADMIN` / `KEYCLOAK_ADMIN_PASSWORD`（デフォルト: admin / admin）。

6. ダミーアプリにアクセスする

   https://example.com/app/

   iframe内にKeycloak（レルム `demo`）のログイン画面が表示されます。レルム・クライアント・ユーザーは初回起動時に `keycloak/import/demo-realm.json` から自動作成されます。

   - **初回**: ユーザー `demo`、パスワード `.env` の `DEMO_USER_PASSWORD` でログインすると、続けてパスキーの登録画面が表示されます。「Register」を押し、OS（Windows Hello等）やスマートフォンでパスキーを作成します。
   - **2回目以降**: ユーザー名欄をクリックするとブラウザの候補にパスキーが表示されます（自動入力）。または「Sign in with Passkey」ボタンを押します。パスワードの入力は不要です。パスワードでのログインも引き続き可能です。

   パスキーの追加・削除は、ログイン後のヘッダーの「マイページ」（https://example.com/app/mypage ）から行えます。

   - **登録**: 「パスキーを登録」を押すと、モーダル内にKeycloakのパスキー登録画面が表示されます。
   - **削除**: 一覧の「削除」を押すと、モーダル内にKeycloakの削除確認画面が表示されます。
   - 前回のログインから5分以上経っている場合は、先にモーダル内で再認証（パスキーまたはパスワード）を求められます。
   - 同じ認証器（同じWindows Hello等）に2つ目のパスキーは登録できません（重複登録の回避）。作り直す場合は、先に古いパスキーを削除してから登録してください。
   - マイページで削除しても端末側のパスキーは残ります（ログイン時の候補に出ますが使えません）。端末の設定から削除してください。利用パターンごとの振る舞いは [docs/external-design.md](docs/external-design.md) の 5.7 を参照。

   アカウントコンソール（https://example.com/auth/realms/demo/account/ の「サインイン」）や管理コンソールのユーザー詳細の「クレデンシャル」タブからも操作できます。

   以前のバージョンで作成した環境ではマイページの一覧が表示されません（`demo` ユーザーにデフォルトロールが未付与のため）。管理コンソールでユーザー `demo` の「ロールマッピング」に `default-roles-demo` を割り当てるか、`docker compose down -v` で作り直してください。

7. 停止する

   ```bash
   docker compose down
   ```

   データ（Postgresボリューム）を含めて削除する場合:

   ```bash
   docker compose down -v
   ```

## 注意

- Keycloakは本番モード（`start`）で起動し、Apacheからの `X-Forwarded-*` ヘッダーを信頼する設定（`KC_PROXY_HEADERS=xforwarded`）にしています。
- ApacheのTLS証明書は `apache/gen-certs.sh` で作成したローカルCA署名の証明書を `apache/certs/` からマウントしています（サーバー証明書の有効期限は397日。再実行するとCAはそのままでサーバー証明書だけ再発行します）。実運用では `apache/certs/server.{crt,key}` を正規の証明書に差し替えてください。
- `PUBLIC_BASE_URL`（`.env`）のホストと `apache/keycloak-proxy.conf` の `ServerName` は一致させてください。`PUBLIC_BASE_URL` + `/auth` がKeycloakの `KC_HOSTNAME` になり、mod_auth_openidcのissuer（`https://example.com/auth/realms/demo`）にも使われます。
- mod_auth_openidcのセッションはApacheの共有メモリに保持するため、Apacheを再起動するとダミーアプリへの再ログインが必要です。
- `.env` は `.gitignore` 対象です。パスワードは必ず変更してください。
