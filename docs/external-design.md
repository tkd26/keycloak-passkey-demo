# 外部設計書：Keycloak + mod_auth_openidc（リバースプロキシ方式）OIDC連携

| 項目 | 内容 |
|---|---|
| 文書バージョン | 1.4（パスキーの性質の根拠として WebAuthn 仕様の記載内容を追加） |
| 作成日 | 2026-10-18 |
| 対象構成 | `docker-compose.yml` 一式（本リポジトリ） |

---

## 1. 概要

### 1.1 目的

Keycloak を OpenID Provider（OP）とし、Apache HTTP Server の `mod_auth_openidc` を Relying Party（RP）とするリバースプロキシ方式の認証基盤を構築する。保護対象の業務アプリ（本構成ではダミーアプリ）は自身で OIDC を実装せず、Apache が付与する HTTP ヘッダーだけでユーザーを識別する。

### 1.2 前提・要件

| No | 要件 |
|---|---|
| R-1 | Keycloak のバージョンは **26.8.1** とする。 |
| R-2 | OIDC クライアント（RP）は Apache の `mod_auth_openidc` で構築し、アプリの前段にリバースプロキシとして配置する。 |
| R-3 | ダミーアプリは、Keycloak のログイン画面を **iframe 内に表示** してログインさせる。 |
| R-4 | ダミーアプリと Keycloak は **同一ドメイン名・同一サブドメイン（同一ホスト名）** で公開する。 |
| R-5 | Keycloak の管理コンソールは `/auth` 配下でのみ公開し、**日本語** で表示する。 |
| R-6 | ログインフローに **パスキー（WebAuthn）による認証** を組み込む。 |
| R-7 | ログイン後にアクセスできる **マイページ** で、ユーザー自身がパスキーを **登録・削除** できる。Keycloak の画面はモーダル内の iframe に表示する。 |

### 1.3 用語

| 用語 | 説明 |
|---|---|
| OP | OpenID Provider。本構成では Keycloak。 |
| RP | Relying Party。本構成では Apache + mod_auth_openidc。 |
| パスキー | WebAuthn の発見可能なクレデンシャル（Discoverable Credential）。ユーザー名・パスワードなしで認証できる。 |
| Conditional UI | ユーザー名入力欄の自動入力候補にパスキーを表示する WebAuthn の仕組み（`mediation: "conditional"`）。 |
| 同一オリジン | スキーム・ホスト・ポートがすべて一致すること。本構成では `https://example.com`。 |
| フロントチャネル | ブラウザを経由する通信（認可リクエスト、ログイン画面、ログアウト）。 |
| バックチャネル | ブラウザを経由しないサーバ間通信（トークン取得、JWKS、UserInfo、Account REST API）。 |
| AIA | Application Initiated Action。認可リクエストに `kc_action` を付けて、Keycloak の必須アクション（パスキー登録・クレデンシャル削除等）をアプリから起動する仕組み。 |
| Account REST API | Keycloak がユーザー本人向けに提供する REST API（`/auth/realms/{realm}/account/*`）。本人のアクセストークンで呼び出す。 |

---

## 2. システム構成

### 2.1 構成図

```mermaid
flowchart LR
    B[ブラウザ]

    subgraph docker[Docker ネットワーク keycloak-net]
        A["apache<br/>Apache 2.4 + mod_auth_openidc 2.4.17<br/>:80 / :443"]
        D["dummy-app<br/>Python :8000"]
        K["keycloak<br/>Keycloak 26.8.1 :8080<br/>パス /auth"]
        I["keycloak-init<br/>起動時設定（ワンショット）"]
        P[("postgres<br/>PostgreSQL 16")]
    end

    AUTHN["認証器<br/>Windows Hello / スマートフォン等"]
    B <-. "WebAuthn" .-> AUTHN

    B -- "HTTPS https://example.com" --> A
    A -- "/app/* （/app/protected/* は認証必須）" --> D
    A -- "/auth/*" --> K
    A -. "バックチャネル<br/>token / certs / userinfo" .-> K
    D -. "バックチャネル<br/>Account REST API" .-> K
    K --> P
    I -. "kcadm（管理 API）" .-> K
```

### 2.2 コンポーネント一覧

| コンテナ | イメージ | 役割 | 外部公開 |
|---|---|---|---|
| `apache` | `debian:trixie-slim` + `apache2` 2.4 + `libapache2-mod-auth-openidc` 2.4.17 | TLS 終端、パスによる振り分け、OIDC RP | 80, 443 |
| `keycloak` | `quay.io/keycloak/keycloak:26.8.1` | OP（認証・トークン発行・ログイン画面） | なし（Apache 経由のみ） |
| `dummy-app` | `python:3.13-alpine`（標準ライブラリのみ） | 保護対象アプリ。iframe でログイン画面を表示。マイページでパスキーを管理 | なし（Apache 経由のみ） |
| `keycloak-init` | `quay.io/keycloak/keycloak:26.8.1`（`kcadm.sh`） | 起動のたびに master レルムの設定（管理コンソール日本語化）を適用して終了する | なし |
| `postgres` | `postgres:16-alpine` | Keycloak の DB | なし |

TLS 証明書は `apache/gen-certs.sh` で作成した `example.com` 専用のローカル CA 署名の証明書を、`apache/certs/` から Apache にマウントする（パスキー利用のため。5.5.4 参照）。

### 2.3 同一オリジン構成の方針（R-3, R-4）

Keycloak とダミーアプリを **同一ホスト `example.com` 上のパスで振り分ける**。これにより以下が成立する。

- Keycloak のログイン画面は既定で `X-Frame-Options: SAMEORIGIN` / `Content-Security-Policy: frame-ancestors 'self'` を返す。親ページ（ダミーアプリ）と同一オリジンなので、**Keycloak 側のセキュリティヘッダーを緩めずに** iframe 表示できる。
- iframe 内で発行される Keycloak の Cookie（`KEYCLOAK_SESSION` 等）と mod_auth_openidc の Cookie はどちらも **ファーストパーティ Cookie** になり、ブラウザのサードパーティ Cookie 制限の影響を受けない。

---

## 3. URL 設計

公開ベース URL：`PUBLIC_BASE_URL`（既定 `https://example.com`）

### 3.1 ルーティング

Apache は上から順に評価する。

| パス | 転送先 | 認証 | 説明 |
|---|---|---|---|
| `/app/protected/*` | `dummy-app:8000` | **必須**（mod_auth_openidc） | 保護対象。未認証時の挙動は 5.3 を参照。 |
| `/app/protected/redirect_uri` | （mod_auth_openidc が処理） | ― | OIDC コールバック、ログアウト。アプリには転送されない。 |
| `/app/*` | `dummy-app:8000` | 不要 | ダミーアプリの公開ページ。 |
| `/auth/*` | `keycloak:8080/auth/*` | ―（Keycloak 自身） | Keycloak 全機能（`/auth/realms/*`, `/auth/admin/*`, `/auth/resources/*` 等）。`KC_HTTP_RELATIVE_PATH=/auth`。 |
| `/` | ― | ― | `/app/` へ 302 リダイレクト。 |
| 上記以外（`/admin`, `/realms` 等） | ― | ― | 404。Keycloak の管理コンソールは `/auth/admin/` 以外からはアクセスできない。 |
| `http://example.com/*` | ― | ― | `https://example.com/` へ 301 リダイレクト。 |

### 3.2 外部 I/F（ブラウザから見える URL）

| No | URL | メソッド | 提供元 | 説明 |
|---|---|---|---|---|
| U-1 | `/app/` | GET | dummy-app | トップ画面（SC-1 / SC-2） |
| U-2 | `/app/protected/login-complete` | GET | dummy-app | iframe 内のログイン完了画面（SC-3） |
| U-3 | `/app/protected/api/me` | GET | dummy-app | ログインユーザー情報 API（JSON） |
| U-9 | `/app/mypage` | GET | dummy-app | マイページ（SC-4） |
| U-10 | `/app/protected/api/passkeys` | GET | dummy-app | パスキー一覧 API（JSON） |
| U-11 | `/app/protected/action-complete` | GET | dummy-app | モーダル iframe 内の AIA 完了画面（SC-5） |
| U-12 | `/app/protected/redirect_uri?iss=<issuer>&target_link_uri=<URL>&auth_request_params=<params>` | GET | mod_auth_openidc | AIA 用の認可リクエスト開始（サードパーティ起動ログイン） |
| U-4 | `/app/protected/redirect_uri` | GET | mod_auth_openidc | 認可コード受信 |
| U-5 | `/app/protected/redirect_uri?logout=<URL>` | GET | mod_auth_openidc | ログアウト開始 |
| U-6 | `/auth/realms/demo/protocol/openid-connect/auth` | GET/POST | Keycloak | 認可エンドポイント（ログイン画面） |
| U-7 | `/auth/realms/demo/protocol/openid-connect/logout` | GET | Keycloak | エンドセッションエンドポイント |
| U-8 | `/auth/admin/` | GET | Keycloak | 管理コンソール（`/auth` は `/auth/admin/master/console/` へリダイレクト） |

---

## 4. 画面設計（ダミーアプリ）

### 4.1 画面一覧

| ID | 画面名 | URL | 表示条件 |
|---|---|---|---|
| SC-1 | トップ（未ログイン） | `/app/` | U-3 が 401 を返したとき |
| SC-2 | トップ（ログイン中） | `/app/` | U-3 が 200 を返したとき |
| SC-3 | ログイン完了（iframe 内） | `/app/protected/login-complete` | iframe 内でログインが完了したとき |
| SC-K | Keycloak ログイン画面 | U-6 | SC-1 の iframe 内に表示。パスワード入力欄、パスキー自動入力、「Sign in with Passkey」ボタンを持つ |
| SC-K2 | Keycloak パスキー登録画面 | Keycloak（必須アクション / AIA） | パスキー未登録で登録が要求されているユーザーがパスワードでログインした直後、iframe 内に表示。SC-4 の［パスキーを登録］でもモーダル iframe 内に表示 |
| SC-4 | マイページ | `/app/mypage` | ログイン中（U-10 が 200）。未ログイン（401）なら `/app/` へ遷移 |
| SC-5 | AIA 完了（モーダル iframe 内） | `/app/protected/action-complete` | モーダル iframe 内で AIA が完了・キャンセルされたとき |
| SC-K3 | Keycloak クレデンシャル削除確認画面 | Keycloak（AIA `delete_credential`） | SC-4 の［削除］でモーダル iframe 内に表示 |
| SC-K4 | Keycloak 再認証画面 | Keycloak | AIA 実行時、前回の認証から一定時間（必須アクションの `max_auth_age`、既定 300 秒）を過ぎていればモーダル iframe 内に表示 |

### 4.2 画面レイアウト

```
SC-1 トップ（未ログイン）                 SC-2 トップ（ログイン中）
+--------------------------------------+  +--------------------------------------+
| Dummy App                            |  | Dummy App   [マイページ][ログアウト] |
+--------------------------------------+  +--------------------------------------+
| 未ログインです。下のフレームから...  |  | ログイン中                           |
| +----------------------------------+ |  |   ユーザー名  demo                   |
| |  iframe                          | |  |   氏名        Demo User              |
| |  (SC-K Keycloak ログイン画面)    | |  |   メール      demo@example.com       |
| |   ユーザー名 [          ]        | |  |   sub         b45a36bb-...           |
| |   パスワード [          ]        | |  |                                      |
| |   [ サインイン ]                 | |  |                                      |
| +----------------------------------+ |  |                                      |
+--------------------------------------+  +--------------------------------------+

SC-4 マイページ                           SC-4 + モーダル（登録 / 削除時）
+--------------------------------------+  +--------------------------------------+
| Dummy App       [トップ][ログアウト] |  | +----------------------------------+ |
+--------------------------------------+  | | パスキーの登録          [閉じる] | |
| パスキー             [パスキーを登録] |  | +----------------------------------+ |
|  名前       登録日時                 |  | | iframe                           | |
|  MyPhone    2026/10/18 12:00  [削除] |  | | (SC-K2 / SC-K3 / SC-K4)          | |
|  Laptop     2026/10/18 13:00  [削除] |  | +----------------------------------+ |
+--------------------------------------+  +--------------------------------------+
```

### 4.3 画面の振る舞い

| 契機 | 動作 |
|---|---|
| SC-1/SC-2 表示時 | `fetch(U-3)` を `X-Requested-With: XMLHttpRequest` 付きで実行。401 なら SC-1、200 なら SC-2 を表示。 |
| SC-1 表示時 | iframe の `src` に U-2 を設定。mod_auth_openidc が iframe を Keycloak（U-6）へリダイレクトし、ログイン画面が iframe 内に表示される。 |
| iframe 内でログイン完了 | iframe が U-4 → U-2 と遷移。SC-3 が `window.parent.postMessage({type:"login-complete"}, origin)` で親へ通知する。 |
| 親が通知を受信 | 送信元オリジンが自オリジンと一致する場合のみ受理し、U-3 を再取得して SC-2 へ切り替える。iframe は破棄する。 |
| [ログアウト] 押下 | トップレベルで U-5（`logout=<PUBLIC_BASE_URL>/app/`）へ遷移する。 |
| SC-3 を直接開いた場合 | 親フレームがないため `/app/` へ遷移する。 |
| SC-2［マイページ］押下 | SC-4 へ遷移する。 |
| SC-4 表示時 | `fetch(U-10)` を `X-Requested-With: XMLHttpRequest` 付きで実行。200 なら一覧を表示、401 なら `/app/` へ遷移する。 |
| SC-4［パスキーを登録］押下 | モーダル（`<dialog>`）を開き、iframe の `src` に U-12（`auth_request_params=kc_action=webauthn-register-passwordless`）を設定する。流れは 5.6 参照。 |
| SC-4［削除］押下 | モーダルを開き、iframe の `src` に U-12（`auth_request_params=kc_action=delete_credential:<クレデンシャル ID>`）を設定する。削除の確認は Keycloak の SC-K3 で行う。 |
| モーダル iframe 内で AIA 完了・キャンセル | iframe が U-4 → U-11 と遷移し、SC-5 が `postMessage({type:"action-complete"}, origin)` で親へ通知する。 |
| 親が通知を受信 / ［閉じる］/ Esc | モーダルを閉じて iframe を破棄し、U-10 を再取得して一覧を更新する。 |
| SC-5 を直接開いた場合 | 親フレームがないため `/app/mypage` へ遷移する。 |

### 4.4 API 仕様：U-3 `/app/protected/api/me`

- 認証済み：`200 OK`

  ```json
  {
    "remote_user": "demo",
    "claims": {
      "sub": "b45a36bb-1518-43fc-b7ba-df177c4d0309",
      "preferred_username": "demo",
      "name": "Demo User",
      "email": "demo@example.com"
    }
  }
  ```

- 未認証：`401 Unauthorized`（mod_auth_openidc が応答。リダイレクトはしない）

### 4.5 API 仕様：U-10 `/app/protected/api/passkeys`

dummy-app が mod_auth_openidc から受け取ったアクセストークン（`OIDC_access_token` ヘッダー）で、バックチャネルの Account REST API `GET http://keycloak:8080/auth/realms/demo/account/credentials?type=webauthn-passwordless` を呼び出し、パスキーだけを返す。

- 認証済み：`200 OK`（`createdDate` は UNIX 時刻（ミリ秒）。`label` は登録時に付けた名前）

  ```json
  {
    "passkeys": [
      { "id": "626a43ad-2dbe-4d85-b496-23a7d39ebec0", "label": "MyPhone", "createdDate": 1792293539320 }
    ]
  }
  ```

- 未認証：`401 Unauthorized`（mod_auth_openidc が応答）
- Keycloak に接続できない、または Account REST API がエラーを返した：`502 Bad Gateway`

---

## 5. 認証・ログアウト方式

### 5.1 ログインフロー（iframe 内 Authorization Code Flow + PKCE）

```mermaid
sequenceDiagram
    autonumber
    participant U as ブラウザ（親: /app/）
    participant F as ブラウザ（iframe）
    participant A as Apache + mod_auth_openidc
    participant D as dummy-app
    participant K as Keycloak

    U->>A: GET /app/
    A->>D: プロキシ
    D-->>U: SC-1（HTML）
    U->>A: fetch /app/protected/api/me（XHR）
    A-->>U: 401（未認証）
    U->>F: iframe src=/app/protected/login-complete
    F->>A: GET /app/protected/login-complete（Sec-Fetch-Dest: iframe）
    A-->>F: 302 → /auth/realms/demo/.../auth（state, nonce, PKCE）
    F->>A: GET 認可エンドポイント
    A->>K: プロキシ
    K-->>F: ログイン画面（X-Frame-Options: SAMEORIGIN）
    F->>K: POST ユーザー名/パスワード（Apache 経由）
    K-->>F: 302 → /app/protected/redirect_uri?code=...
    F->>A: GET redirect_uri
    A->>K: POST /token（バックチャネル、client_secret_basic）
    K-->>A: ID トークン / アクセストークン
    A->>K: GET /userinfo（バックチャネル）
    A-->>F: 302 → /app/protected/login-complete（セッション Cookie 発行）
    F->>A: GET /app/protected/login-complete
    A->>D: プロキシ（OIDC_CLAIM_* ヘッダー付与）
    D-->>F: SC-3
    F->>U: postMessage("login-complete")
    U->>A: fetch /app/protected/api/me
    A->>D: プロキシ（OIDC_CLAIM_* ヘッダー付与）
    D-->>U: 200 JSON → SC-2 表示
```

### 5.2 ログアウトフロー（RP-Initiated Logout）

```mermaid
sequenceDiagram
    autonumber
    participant U as ブラウザ
    participant A as Apache + mod_auth_openidc
    participant K as Keycloak

    U->>A: GET /app/protected/redirect_uri?logout=https://example.com/app/
    A-->>U: 302 → /auth/realms/demo/.../logout?id_token_hint=...&post_logout_redirect_uri=...（RP セッション破棄）
    U->>K: GET エンドセッションエンドポイント（Apache 経由）
    K-->>U: 302 → /app/（Keycloak セッション破棄）
    U->>A: GET /app/ → SC-1
```

### 5.3 未認証リクエストの扱い（`/app/protected/*`）

mod_auth_openidc は既定で、`Sec-Fetch-Dest` が `document` 以外のリクエストを「ブラウザ遷移ではない」と判定し、ログイン画面へリダイレクトせずに 401 を返す。iframe 内でログインを開始するには `iframe` も遷移として扱う必要があるため、`OIDCUnAuthAction` の判定式を以下のとおり変更している（mod_auth_openidc 同梱サンプルに記載の方法）。

| リクエストの種類 | 判定 | 応答 |
|---|---|---|
| トップレベル遷移（`Sec-Fetch-Dest: document`） | 認証開始 | 302 → Keycloak |
| iframe 内遷移（`Sec-Fetch-Dest: iframe`） | 認証開始 | 302 → Keycloak |
| `X-Requested-With: XMLHttpRequest` | 非ブラウザ | 401 |
| `Sec-Fetch-Mode` が `navigate` 以外（fetch / 画像等） | 非ブラウザ | 401 |
| `Accept` に `text/html` / `application/xhtml+xml` / `*/*` を含まない | 非ブラウザ | 401 |

### 5.4 アプリへ引き渡す情報

mod_auth_openidc は認証済みリクエストに以下のヘッダーを付与してダミーアプリへ転送する。クライアントが同名ヘッダーを送ってきた場合は mod_auth_openidc が除去してから付与する（`/app/protected/*` のみ）。

| ヘッダー | 内容 |
|---|---|
| `OIDC_CLAIM_sub` | ユーザー ID |
| `OIDC_CLAIM_preferred_username` | ユーザー名 |
| `OIDC_CLAIM_name` | 氏名 |
| `OIDC_CLAIM_email` | メールアドレス |
| `OIDC_CLAIM_*` | その他 ID トークン / UserInfo のクレーム |
| `X-Remote-User` | `REMOTE_USER`（`preferred_username`） |
| `OIDC_access_token` | アクセストークン（`OIDCPassAccessToken On`）。U-10 で Account REST API を呼ぶために使う。有効期限の 30 秒前に mod_auth_openidc がリフレッシュトークンで更新する（`OIDCRefreshAccessTokenBeforeExpiry 30`） |

ダミーアプリは **`/app/protected/*` で受け取ったヘッダーだけを信頼する**。`/app/*`（公開）では mod_auth_openidc を通らないため、同名ヘッダーを信頼してはならない。

---

### 5.5 パスキー認証（R-6）

#### 5.5.1 認証方式

Keycloak 26.8.1 の標準機能（`PASSKEYS` フィーチャー、既定で有効）を使い、demo レルムのパスワードレス WebAuthn ポリシーで **パスキーを有効化**（`webAuthnPolicyPasswordlessPasskeysEnabled=true`）する。ブラウザフロー（認証フロー定義）は既定のまま変更せず、ユーザー名・パスワード画面にパスキー認証が組み込まれる。

| ログイン方法 | 操作 | 備考 |
|---|---|---|
| パスキー（自動入力） | ユーザー名欄をクリックし、ブラウザが表示するパスキー候補を選ぶ | Conditional UI。ユーザー名・パスワードの入力不要 |
| パスキー（ボタン） | 「Sign in with Passkey」を押し、OS のダイアログで認証する | ユーザー名・パスワードの入力不要 |
| パスワード | ユーザー名とパスワードを入力する | 従来どおり利用可能 |

パスキーはユーザー検証（生体認証・PIN）必須のため、パスキー単独で多要素相当の認証となる。

#### 5.5.2 パスキーの登録

| 方法 | 説明 |
|---|---|
| マイページ（SC-4） | ユーザー自身が［パスキーを登録］［削除］から AIA で登録・削除する（5.6）。 |
| 必須アクション | ユーザーに必須アクション「Webauthn Register Passwordless」（`webauthn-register-passwordless`）を設定すると、次回パスワードログイン直後に SC-K2 が表示される。テストユーザー `demo` には初期状態で設定済み。登録完了で必須アクションは解除される。 |
| アカウントコンソール | ユーザー自身が `/auth/realms/demo/account/` の「サインイン」から追加・削除する（マイページと同じ操作ができる）。 |
| 管理コンソール | 管理者がユーザー詳細の「必須アクション」に設定する、または「クレデンシャル」タブから削除する。 |

#### 5.5.3 ログインフロー（パスキー）

```mermaid
sequenceDiagram
    autonumber
    participant U as ブラウザ（親: /app/）
    participant F as ブラウザ（iframe）
    participant N as 認証器
    participant A as Apache + mod_auth_openidc
    participant K as Keycloak

    Note over U,K: 5.1 の手順 1〜10 と同様に、iframe から Keycloak の認可エンドポイントへ遷移する
    K-->>F: SC-K（WebAuthn チャレンジを含む）
    F->>N: navigator.credentials.get()（rpId=example.com、userVerification=required）
    N-->>F: 署名付きアサーション（ユーザーハンドル含む）
    F->>K: POST アサーション（Apache 経由）
    K->>K: 署名・チャレンジ・オリジン検証、ユーザー特定
    K-->>F: 302 → /app/protected/redirect_uri?code=...
    Note over U,K: 以降は 5.1 の手順 14 以降と同じ（トークン取得 → postMessage → SC-2）
```

#### 5.5.4 前提条件

| 項目 | 内容 |
|---|---|
| 安全なコンテキスト | WebAuthn は HTTPS 必須。さらに Chrome / Edge は **証明書エラーのあるページで WebAuthn を拒否する**。そのため自己署名証明書ではなく、ローカル CA（`apache/certs/ca.crt`）をブラウザ側 OS に信頼させたうえで、その CA が署名したサーバー証明書を使う。 |
| RP ID | `example.com`（ポリシーの RP ID は空欄＝アクセス中のホスト名）。ホスト名を変更すると既存のパスキーは使えなくなる。 |
| iframe | WebAuthn の Permissions Policy（`publickey-credentials-get` / `publickey-credentials-create`）の既定値は `self`。親ページと Keycloak が同一オリジンのため、iframe に `allow` 属性を付けずに登録・認証ができる（R-4 の効果）。 |
| 認証器 | プラットフォーム認証器（Windows Hello、Touch ID 等）、スマートフォン（ハイブリッド）、セキュリティキーのいずれか。 |

### 5.6 マイページでのパスキー管理（R-7）

#### 5.6.1 方式

| 操作 | 方式 | 理由 |
|---|---|---|
| 一覧 | dummy-app がユーザー本人のアクセストークンで Account REST API を呼ぶ（4.5） | 管理者権限を使わず、本人のクレデンシャルだけを参照する。トークンはブラウザに渡さない。 |
| 登録 | AIA `kc_action=webauthn-register-passwordless` をモーダル iframe 内で実行 | WebAuthn のチャレンジ生成・検証は RP（Keycloak）が行うため、登録画面は Keycloak が提供する。 |
| 削除 | AIA `kc_action=delete_credential:<クレデンシャル ID>` をモーダル iframe 内で実行 | 削除確認と（必要に応じた）再認証を Keycloak に任せる。 |

AIA の認可リクエストは mod_auth_openidc に開始させる（state・nonce・PKCE を mod_auth_openidc が管理するため）。mod_auth_openidc のサードパーティ起動ログイン（`redirect_uri?iss=...&target_link_uri=...`）に `auth_request_params` を付けると、その値が認可リクエストに追加される。

```
/app/protected/redirect_uri
  ?iss=https://example.com/auth/realms/demo
  &target_link_uri=https://example.com/app/protected/action-complete
  &auth_request_params=kc_action%3Dwebauthn-register-passwordless   （URL エンコード）
```

AIA 完了後、Keycloak は通常のログインと同様に認可コードを返し、mod_auth_openidc はトークンを取得し直してセッションを更新する。完了・キャンセルの結果（`kc_action_status`）はアプリに渡らないため、マイページはモーダルを閉じたときに必ず一覧を再取得する。

#### 5.6.2 一覧表示フロー

```mermaid
sequenceDiagram
    autonumber
    participant U as ブラウザ（/app/mypage）
    participant A as Apache + mod_auth_openidc
    participant D as dummy-app
    participant K as Keycloak

    U->>A: fetch /app/protected/api/passkeys（XHR）
    A->>A: セッション確認（期限が近ければアクセストークンをリフレッシュ）
    A->>D: プロキシ（OIDC_CLAIM_* / OIDC_access_token ヘッダー付与）
    D->>K: GET /auth/realms/demo/account/credentials?type=webauthn-passwordless<br/>Authorization: Bearer（バックチャネル）
    K-->>D: クレデンシャル一覧
    D-->>U: 200 JSON → 一覧表示
```

#### 5.6.3 登録・削除フロー（AIA）

```mermaid
sequenceDiagram
    autonumber
    participant U as ブラウザ（親: /app/mypage）
    participant F as ブラウザ（モーダル iframe）
    participant N as 認証器
    participant A as Apache + mod_auth_openidc
    participant K as Keycloak

    U->>F: モーダルを開き iframe src=U-12（auth_request_params=kc_action=...）
    F->>A: GET /app/protected/redirect_uri?iss=...&target_link_uri=...&auth_request_params=...
    A-->>F: 302 → 認可エンドポイント（state, nonce, PKCE, kc_action）
    F->>K: GET 認可エンドポイント（Apache 経由、SSO Cookie 付き）
    opt 前回の認証から max_auth_age（既定 300 秒）経過
        K-->>F: SC-K4 再認証画面（パスキー / パスワード）
        F->>K: 再認証
    end
    alt 登録（webauthn-register-passwordless）
        K-->>F: SC-K2 パスキー登録画面
        F->>N: navigator.credentials.create()（rpId=example.com）
        N-->>F: 公開鍵クレデンシャル
        F->>K: POST 登録
    else 削除（delete_credential:<ID>）
        K-->>F: SC-K3 削除確認画面
        F->>K: POST 確認（削除）
    end
    K-->>F: 302 → /app/protected/redirect_uri?code=...&kc_action_status=success
    F->>A: GET redirect_uri
    A->>K: POST /token（バックチャネル）
    A-->>F: 302 → /app/protected/action-complete（セッション更新）
    F->>A: GET /app/protected/action-complete → SC-5
    F->>U: postMessage("action-complete")
    U->>U: モーダルを閉じ、5.6.2 で一覧を再取得
```

キャンセル（SC-K2 / SC-K3 の Cancel）時も `kc_action_status=cancelled` で同じ経路を戻る。

#### 5.6.4 前提条件

| 項目 | 内容 |
|---|---|
| ユーザーのロール | Account REST API の呼び出しには `account` クライアントのロール `view-profile` / `manage-account` が必要。レルムのデフォルトロール `default-roles-demo` に含まれる。レルムインポートで作成したユーザーには自動付与されないため、`demo-realm.json` のユーザーに `realmRoles: ["default-roles-demo"]` を指定している。このロールがあるとアクセストークンの `aud` に `account` が入る。 |
| 必須アクション | `webauthn-register-passwordless` と `delete_credential` が有効であること（既定で有効）。 |
| 重複登録の回避 | パスワードレス WebAuthn ポリシーの「同じ認証器での登録を回避する」を有効にする（5.7.4 D-1）。 |
| iframe | 5.5.4 と同じく、同一オリジンのため `allow` 属性なしで WebAuthn の登録ができる。 |

### 5.7 パスキーの利用パターンと振る舞い

#### 5.7.1 前提となるパスキーの性質

ユースケースごとの振る舞いは、以下の性質から決まる。各性質の根拠となる仕様の記載内容は 5.7.2 に示す。

| No | 性質 | 本構成への影響 |
|---|---|---|
| P-1 | パスキーは「認証器内の秘密鍵」と「Keycloak に保存された公開鍵」の組で成り立つ。どちらか一方だけを削除できる。 | マイページで削除すると Keycloak 側だけが消え、端末の秘密鍵は残る（逆も同様）。 |
| P-2 | WebAuthn には、サイト（RP）が端末内のパスキーを列挙・削除する手段がない（プライバシー保護のため）。 | アプリ・Keycloak から端末内のパスキーは削除できない。端末側の削除はユーザーの操作で行う。 |
| P-3 | パスキーでのログイン（自動入力・「Sign in with Passkey」）はユーザー名が未確定の段階で行うため、Keycloak は使用可能なパスキーを指定しない（`allowCredentials` なし）。 | 端末内にある `example.com` 用のパスキーが、Keycloak に登録済みかどうかに関係なくすべてログイン候補に表示される。 |
| P-4 | パスキーは保存先によって、作成した端末だけで使えるもの（Windows Hello、セキュリティキー等）と、同期されて他の端末でも使えるもの（Google パスワード マネージャー、iCloud キーチェーン等）がある。 | 「認証器」の単位は、前者は端末、後者は同期アカウントになる。 |
| P-5 | 認証器はパスキーを「RP ID とユーザーハンドル（Keycloak のユーザー ID）の組」をキーにして保存するため、同じ組のパスキーを新しく作ると既存のものを上書きする（仕様の認証器モデル上の動作）。 | 対策なしで同じ認証器に2回登録すると、Keycloak には2件残るのに、古い1件は端末から消えて使えなくなる。5.7.4 の設定でこれを防ぐ。 |
| P-6 | 選択画面に表示されるのはユーザー名（`demo`）と保存先（Windows Hello 等）で、Keycloak 側のラベル（登録時に付けた名前）は表示されない。 | 複数のパスキーがある場合、ユーザーは保存先で見分ける。 |

#### 5.7.2 仕様上の根拠

5.7.1 の各性質と、5.7.3 の振る舞いの根拠となる W3C WebAuthn 仕様の記載内容を示す。原文は英語のまま抜粋し、要旨を付す。

参照仕様：W3C「Web Authentication: An API for accessing Public Key Credentials - Level 3」W3C Recommendation, 25 August 2026（[https://www.w3.org/TR/2026/REC-webauthn-3-20260825/](https://www.w3.org/TR/2026/REC-webauthn-3-20260825/)）。以下「§」は同仕様の節番号。パスキーは同仕様の Discoverable Credential（§4 用語）の別名である。

| 性質 | 仕様の該当箇所 | 記載内容（原文抜粋） | 要旨 |
|---|---|---|---|
| P-1 | §4 用語「Credential Key Pair / Credential Public Key / Credential Private Key」 | "A credential key pair is a pair of asymmetric cryptographic keys generated by an authenticator and scoped to a specific WebAuthn Relying Party." "The credential public key is returned to the Relying Party during a registration ceremony." "The credential private key is bound to a particular authenticator - its managing authenticator - and is expected to never be exposed to any other party, not even to the owner of the authenticator." | 鍵ペアは認証器が生成し、公開鍵は RP（Keycloak）へ渡され、秘密鍵は認証器から出ない。保存場所が別々なので、片方だけを削除できる。 |
| P-2 | §5.1.10 Signal Credential Changes to the Authenticator | "WebAuthn Relying Parties may use these signal methods to inform authenticators of the state of public key credentials, so that incorrect or revoked credentials may be updated, removed, or hidden. Clients provide this functionality opportunistically, since an authenticator may not support updating its credentials map or may not be attached at the time the request is made. Furthermore, in order to avoid revealing information about a user's credentials without user consent, signal methods do not indicate whether the operation succeeded." | RP が認証器に対してできるのは「通知」まで。削除するかどうかは認証器側が決め、成否も RP には返らない。 |
| P-2 | §14.5.2 Authentication Ceremony Privacy | "In order to protect users from being identified without consent, implementations ... need to take care to not leak information that could enable a malicious WebAuthn Relying Party to distinguish between these cases ...: A named credential is not available. A named credential is available, but the user does not consent to use it." | RP が端末内のクレデンシャルの有無を探れないように設計されている。したがって RP が端末内のパスキーを列挙・削除する API は存在しない。 |
| P-3 | §4 用語「Discoverable Credential」 | "A Client-side discoverable Public Key Credential Source, or Discoverable Credential for short, is a public key credential source that is discoverable and usable in authentication ceremonies where the Relying Party does not provide any credential IDs, i.e., the Relying Party invokes navigator.credentials.get() with an empty allowCredentials argument. This means that the Relying Party does not necessarily need to first identify the user." | パスキーは、RP がクレデンシャル ID を指定せずに（ユーザーを特定せずに）認証を開始できるクレデンシャルである。 |
| P-3 | §6.3.3 The authenticatorGetAssertion Operation | "Otherwise (allowCredentialDescriptorList was not supplied), for each key → credSource of this authenticator's credentials map, append credSource to credentialOptions. Remove any items from credentialOptions whose rpId is not equal to rpId." "Prompt the user to select a public key credential source selectedCredential from credentialOptions." | `allowCredentials` の指定がなければ、認証器内のその RP ID のパスキーがすべて候補になり、ユーザーが選ぶ。認証器は RP 側で削除済みかどうかを知らないため、削除済みのものも候補に入る。 |
| P-3 | §5.5 `allowCredentials` | "If the user account to authenticate is already identified (e.g., if the user has entered a username), then the Relying Party SHOULD use this member to list credential descriptors for credential records in the user account." | 候補を絞り込めるのは、ユーザーが特定済み（ユーザー名入力後など）で RP が `allowCredentials` を指定した場合だけである。 |
| P-4 | §6.1.3 Credential Backup State | BE=0, BS=0: "The credential is a single-device credential." BE=1: "The credential is a multi-device credential ..." "When the BE flag is set to 0, the credential is a single-device credential and the generating authenticator will never allow the credential to be backed up. A single-device credential is not resilient to single device loss. Relying Parties SHOULD ensure that each user account has additional authenticators registered and/or an account recovery process in place." | パスキーには、作成した端末から出ない single-device credential と、同期される multi-device credential がある（認証器データの BE / BS フラグで区別）。前者は端末紛失に弱いため、RP は追加の認証器の登録か回復手段を用意すべきとされる（UC-10、UC-11 の根拠）。 |
| P-5 | §6 WebAuthn Authenticator Model | "Each authenticator stores a credentials map, a map from (rpId, userHandle) to public key credential source." | 認証器は (RP ID, ユーザーハンドル) をキーにしてパスキーを保存する。 |
| P-5 | §6.3.2 The authenticatorMakeCredential Operation（保存） | "If requireResidentKey is true or the authenticator chooses to create a client-side discoverable public key credential source: Let credentialId be a new credential id. ... Let credentials be this authenticator's credentials map. Set credentials[(rpEntity.id, userHandle)] to credentialSource." | 同じキーにパスキーを作ると、既存のエントリが新しいものに置き換わる（上書き）。§6 は抽象モデルだが、認証器が備えるべき論理動作として定義されている。 |
| P-5（D-1） | §5.4 `excludeCredentials` | "The Relying Party SHOULD use this OPTIONAL member to list any existing credentials mapped to this user account (as identified by user.id). This ensures that the new credential is not created on an authenticator that already contains a credential mapped to this user account. If it would be, the client is requested to instead guide the user to use a different authenticator, or return an error if that fails." | RP は登録時に、そのユーザーの既存クレデンシャルを `excludeCredentials` に列挙すべき（SHOULD）とされる。D-1 の設定はこれに従うものである。 |
| P-5（UC-3） | §6.3.2 The authenticatorMakeCredential Operation（除外） | "If looking up descriptor.id in this authenticator returns non-null, and the returned item's RP ID and type match rpEntity.id and excludeCredentialDescriptorList.type respectively, then collect an authorization gesture confirming user consent for creating a new credential. The authorization gesture MUST include a test of user presence. If the user confirms consent to create a new credential return an error code equivalent to "InvalidStateError" and terminate the operation." "Note: The purpose of this authorization gesture is not to proceed with creating a credential, but for privacy reasons to authorize disclosure of the fact that descriptor.id is bound to this authenticator." | 除外リストのパスキーを持つ認証器は、ユーザーの在席確認を経てから `InvalidStateError` で作成を拒否する。在席確認は「その認証器に登録済みである」という事実を RP に明かすことへの同意のためである。 |
| P-6 | §5.4.3 `PublicKeyCredentialUserEntity`（`name` / `displayName`） | name: "When inherited by PublicKeyCredentialUserEntity, it is a human-palatable identifier for a user account. This identifier is the primary value displayed to users by Clients to help users understand with which user account a credential is associated." displayName: "A human-palatable name for the user account, intended only for display." | 選択画面でクライアントが表示するのは、登録時に RP が渡したユーザー名・表示名である。RP がクレデンシャルごとに付けるラベル（Keycloak の「Passkey (Default Label)」等）は登録オプションに含まれないため、選択画面には表示されない。 |
| UC-6 | §7.2 Verifying an Authentication Assertion | "If the user was not identified before the authentication ceremony was initiated, verify that response.userHandle is present. Verify that the user account identified by response.userHandle contains a credential record whose id equals credential.rawId." | RP は、提示されたクレデンシャル ID が自身のクレデンシャルレコードにあることを検証する。RP 側で削除済みのパスキーはこの検証で失敗する。 |

補足：

- 本構成の Keycloak は、ユーザーハンドルに Keycloak のユーザー ID を使い、登録時の `name` にユーザー名（`demo`）を設定する。
- 実際の認証器（Windows Hello、Google パスワード マネージャー、iCloud キーチェーン等）の画面表示や上書き・除外時の挙動の細部は実装ごとに異なり得る。本書の記述は仕様に基づくもので、各認証器での実機確認は行っていない。

#### 5.7.3 ユースケース別の振る舞い

| No | ユースケース | 本構成での振る舞い | 補足・ユーザーへの推奨 |
|---|---|---|---|
| UC-1 | 初回のパスキー登録 | 必須アクションを設定されたユーザーがパスワードでログインした直後、iframe 内に SC-K2 が表示される（5.5.2）。マイページの［パスキーを登録］からも登録できる。 | ― |
| UC-2 | 別の端末用にパスキーを追加する | マイページ［パスキーを登録］で SC-K2 が開く。その端末でマイページを開いて登録するか、OS の選択画面で「別のデバイスを使用」を選び、スマートフォンで QR コードを読み取って登録する。一覧に1件追加される。 | 端末ごとに識別しやすい名前を付けて登録する（P-6 により、名前はマイページでの見分けに使う）。 |
| UC-3 | 同じ認証器に2つ目のパスキーを登録しようとする | 登録画面が登録済みパスキーの ID を除外リスト（`excludeCredentials`）として渡すため、認証器が作成を拒否する。仕様上、認証器は拒否する前にユーザーのタッチ等（ユーザー在席確認）を求めるため、ユーザーが一度操作した後に、ブラウザが「このデバイスには既にパスキーがあります」といった趣旨を表示し、Keycloak の画面はエラー（英語）になる。［閉じる］でモーダルを閉じると一覧を再取得し、件数は変わらない。 | 5.7.4 の設定による。同期型（P-4）の場合は、同期アカウント内に既にあれば拒否される。 |
| UC-4 | 同じ端末でパスキーを作り直す | マイページで古いパスキーを［削除］してから［パスキーを登録］する。削除済みのパスキーは除外リストに入らないため、新規作成できる。端末内の古いパスキーは上書きされるか、併存して残る（UC-6）。 | 削除 → 登録の順で操作する。 |
| UC-5 | マイページでパスキーを削除する | ［削除］でモーダル内に SC-K3（削除確認）が開く。前回の認証から `max_auth_age`（既定 300 秒）を過ぎていれば、先に SC-K4（再認証）を求める。確認後、Keycloak から削除され、一覧から消える。 | 端末内のパスキーは残る（P-1、P-2）。端末側でも削除するよう案内する（下記の削除手順）。 |
| UC-6 | Keycloak から削除済みのパスキーがログイン候補に出る | 端末に残っているため候補に表示される（P-3）。選択すると、Keycloak に対応するクレデンシャルレコードがないため検証（WebAuthn §7.2）で失敗し、ログイン画面にエラーが表示される。 | 別のパスキーかパスワードでログインし直す。端末側のパスキーを削除すれば候補から消える。 |
| UC-7 | 端末側（OS 設定等）だけでパスキーを削除する | Keycloak には残り、マイページの一覧にも表示され続ける。その端末ではそのパスキーを使えない。 | マイページからも削除する。 |
| UC-8 | 複数のパスキーを登録した状態でログインする | 自動入力・「Sign in with Passkey」のどちらも、OS／ブラウザの選択画面に端末内の候補が並び、どれを選んでもログインできる（Keycloak に登録済みのもの）。 | ― |
| UC-9 | 同期型パスキーを使う | 同じ同期アカウントでサインインしている他の端末でもそのまま使える。マイページ上は1件のまま。 | ― |
| UC-10 | すべてのパスキーを削除する | 削除できる（最後の1件の削除も制限しない）。パスワードでのログインは引き続き可能なので、締め出されない。 | ― |
| UC-11 | 端末を紛失した | 別の端末からパスキー（同期型・別の認証器）またはパスワードでログインし、マイページで紛失した端末のパスキーを削除する。以降、その端末のパスキーではログインできない。 | 紛失に備え、2つ以上の認証器にパスキーを登録しておく。 |
| UC-12 | ログインから時間が経ってから登録・削除する | 前回の認証から `max_auth_age`（既定 300 秒）を過ぎていれば、モーダル内で再認証（パスキーまたはパスワード）を求められる。 | ― |
| UC-13 | 登録・削除の途中でやめる | SC-K2 / SC-K3 の Cancel、またはモーダルの［閉じる］／Esc でやめられる。いずれの場合も一覧を再取得し、変更はない。ログイン状態は保たれる。 | ― |

端末側のパスキー削除手順（ユーザー向け案内）：

| 保存先 | 削除場所 |
|---|---|
| Windows Hello | 設定 → アカウント → パスキー |
| Google パスワード マネージャー（Chrome） | `chrome://password-manager/passwords` |
| iCloud キーチェーン（iPhone / Mac） | パスワード アプリ |

#### 5.7.4 設計上の考慮点

| No | 考慮点 | 採用した方式 | 理由 |
|---|---|---|---|
| D-1 | 同じ認証器への重複登録（P-5） | パスワードレス WebAuthn ポリシー「同じ認証器での登録を回避する」を有効にする（`webAuthnPolicyPasswordlessAvoidSameAuthenticatorRegister=true`）。登録画面は、ユーザーの登録済みパスキーの WebAuthn クレデンシャル ID を `excludeCredentialIds` として認証器に渡す。 | 上書きによって Keycloak に使えないパスキーが残る状態を、登録の時点で防ぐ。Keycloak から削除済みのパスキーは除外リストに入らないため、作り直し（UC-4）は妨げない。 |
| D-2 | 削除時の誤操作・なりすまし | 削除は AIA `delete_credential` で行い、Keycloak の確認画面と、`max_auth_age` 経過時の再認証を挟む。 | アプリに管理者権限を持たせず、本人確認を Keycloak に任せる（S-9）。 |
| D-3 | 登録・削除の結果の取得 | 結果（`kc_action_status`）は mod_auth_openidc が受け取りアプリに渡らないため、モーダルを閉じるたびに一覧を再取得する。 | 成功・キャンセル・エラーのどの場合も、表示を Keycloak の状態に合わせる。 |
| D-4 | 最後のパスキーの削除 | 制限しない。 | パスワードログインを残しており、パスキーが0件でも締め出されない（UC-10）。 |
| D-5 | 端末に残る無効なパスキー（UC-6） | 本バージョンでは対処しない（ユーザーによる端末側の削除に委ねる）。 | P-2 によりサーバーからは削除できない。Keycloak 26.8.1 は WebAuthn Signal API を使っていない（テーマ・サービスの jar を検索して確認済み）。 |
| D-6 | パスキーの識別 | 一覧には Keycloak 側のラベルと登録日時を表示する。ラベルの変更機能は設けない。 | 選択画面にはラベルが表示されない（P-6）ため、ラベルはマイページでの識別にだけ使う。 |

#### 5.7.5 今後の検討事項

| No | 項目 | 内容 |
|---|---|---|
| F-1 | WebAuthn Signal API | 登録・削除の後にマイページから `PublicKeyCredential.signalAllAcceptedCredentials()` で有効なパスキーの一覧を通知すると、対応する認証器（Google パスワード マネージャー、Apple 等）が無効なパスキーを削除・非表示にする（UC-6 の軽減）。未対応の環境では何も起きない。実装には、WebAuthn のクレデンシャル ID とユーザーハンドルをアプリで取得する方法の確認が必要。ログイン失敗時の `signalUnknownCredential()` は Keycloak のログインテーマのカスタマイズが必要。 |
| F-2 | マイページでの案内 | 登録ボタン付近に「同じ端末で作り直す場合は先に削除する」（UC-4）、削除後に「端末側のパスキーも削除する」（UC-5）の案内を表示する。 |
| F-3 | Keycloak 画面の日本語化 | SC-K2〜SC-K4 とエラー画面は英語表示。demo レルムの国際化を有効にすれば日本語化できる。 |

## 6. 設定仕様

### 6.1 Keycloak

| 項目 | 設定値 | 備考 |
|---|---|---|
| バージョン | 26.8.1 | |
| 起動モード | `start --import-realm`（本番モード） | 起動時に `keycloak/import/*.json` を取り込む。既存レルムは上書きしない。 |
| `KC_HTTP_RELATIVE_PATH` | `/auth` | Keycloak の全エンドポイントを `/auth` 配下で提供する。 |
| `KC_HOSTNAME` | `PUBLIC_BASE_URL` + `/auth`（例 `https://example.com/auth`） | URL 形式で指定し、バックチャネル経由でも issuer を `https://example.com/auth/realms/demo` に固定する。 |
| `KC_PROXY_HEADERS` | `xforwarded` | |
| `KC_HTTP_ENABLED` | `true` | TLS は Apache で終端。8080 は Docker ネットワーク内のみ。 |

レルム `demo`（`keycloak/import/demo-realm.json`）：

| 項目 | 設定値 |
|---|---|
| `sslRequired` | `external` |
| `X-Frame-Options` | `SAMEORIGIN` |
| `Content-Security-Policy` | `frame-src 'self'; frame-ancestors 'self'; object-src 'none';` |
| ユーザー登録 / パスワードリセット | 無効 |
| パスワードレス WebAuthn ポリシー：パスキー | 有効（`webAuthnPolicyPasswordlessPasskeysEnabled=true`） |
| 同：RP 名 | `Dummy App` |
| 同：RP ID | 空欄（アクセス中のホスト名 `example.com`） |
| 同：Resident Key（発見可能なクレデンシャル） | `required` |
| 同：ユーザー検証 | `required` |
| 同：署名アルゴリズム | `ES256`, `RS256`（既定） |
| 同：同じ認証器での登録を回避する | 有効（`webAuthnPolicyPasswordlessAvoidSameAuthenticatorRegister=true`）。既存レルムにも `configure.sh` が起動のたびに適用する |
| ログイン画面の言語 | 英語（既定。国際化は未設定） |

クライアント `dummy-app`：

| 項目 | 設定値 |
|---|---|
| クライアント種別 | コンフィデンシャル（`client-secret`） |
| フロー | Standard Flow のみ（Implicit / Direct Access Grants 無効） |
| PKCE | `S256` 必須 |
| Root URL | `PUBLIC_BASE_URL` |
| Valid redirect URIs | `/app/protected/redirect_uri` |
| Valid post logout redirect URIs | `/app/*` |
| クライアントシークレット | 環境変数 `OIDC_CLIENT_SECRET` |

テストユーザー：`demo`（パスワードは `DEMO_USER_PASSWORD`、メール `demo@example.com`、必須アクション `webauthn-register-passwordless`、レルムロール `default-roles-demo`）

master レルム（`keycloak/init/configure.sh` が起動のたびに適用。インポートは既存の master レルムに反映されないため）。同スクリプトは demo レルムの「同じ認証器での登録を回避する」も有効にする（インポート済みの既存レルムに反映するため）：

| 項目 | 設定値 | 備考 |
|---|---|---|
| 国際化 | 有効 | |
| 対応ロケール | `ja` のみ | ブラウザの言語設定に関係なく、管理コンソールとそのログイン画面を日本語で表示する |
| 既定ロケール | `ja` | |
| 管理者ユーザーの `locale` 属性 | `ja` | |

### 6.2 mod_auth_openidc（`apache/keycloak-proxy.conf`）

| ディレクティブ | 設定値 | 備考 |
|---|---|---|
| `OIDCProviderIssuer` | `${PUBLIC_BASE_URL}/auth/realms/demo` | |
| `OIDCProviderAuthorizationEndpoint` | `${PUBLIC_BASE_URL}/auth/realms/demo/protocol/openid-connect/auth` | フロントチャネル |
| `OIDCProviderEndSessionEndpoint` | `${PUBLIC_BASE_URL}/auth/realms/demo/protocol/openid-connect/logout` | フロントチャネル |
| `OIDCProviderTokenEndpoint` | `http://keycloak:8080/auth/realms/demo/protocol/openid-connect/token` | バックチャネル |
| `OIDCProviderJwksUri` | `http://keycloak:8080/auth/realms/demo/protocol/openid-connect/certs` | バックチャネル |
| `OIDCProviderUserInfoEndpoint` | `http://keycloak:8080/auth/realms/demo/protocol/openid-connect/userinfo` | バックチャネル |
| `OIDCProviderTokenEndpointAuth` | `client_secret_basic` | |
| `OIDCClientID` / `OIDCClientSecret` | `dummy-app` / `${OIDC_CLIENT_SECRET}` | |
| `OIDCRedirectURI` | `/app/protected/redirect_uri` | |
| `OIDCScope` | `openid profile email` | |
| `OIDCPKCEMethod` | `S256` | |
| `OIDCSessionType` | `server-cache`（共有メモリ） | |
| `OIDCSessionInactivityTimeout` | 1800 秒 | |
| `OIDCSessionMaxDuration` | 28800 秒 | |
| `OIDCCookie` / `OIDCCookiePath` | `mod_auth_openidc_session` / `/app/` | Keycloak の Cookie とパスを分離 |
| `OIDCCookieSameSite` | `On`（Lax） | 同一サイトのため iframe 内でも送信される |
| `OIDCRemoteUserClaim` | `preferred_username` | |
| `OIDCPassClaimsAs` | `headers` | |
| `OIDCPassAccessToken` | `On` | アクセストークンを `OIDC_access_token` ヘッダーでアプリへ渡す（5.4） |
| `OIDCRefreshAccessTokenBeforeExpiry` | 30 秒 | アクセストークン（既定の有効期限 5 分）を期限前にリフレッシュする |
| `OIDCUnAuthAction` | `401` ＋ iframe 許可の判定式 | 5.3 参照 |

OP メタデータの自動取得（`OIDCProviderMetadataURL`）は使わず、エンドポイントを個別に指定している。ブラウザ向けは公開 URL、サーバ間通信は Docker 内部の `keycloak:8080` を使い分けるためである。

### 6.3 環境変数（`.env`）

| 変数 | 既定値 | 用途 |
|---|---|---|
| `PUBLIC_BASE_URL` | `https://example.com` | 公開 URL。`KC_HOSTNAME`（+ `/auth`）、issuer、Root URL に使用。 |
| `OIDC_CLIENT_SECRET` | ― | クライアント `dummy-app` のシークレット（Keycloak と Apache で共有） |
| `OIDC_CRYPTO_PASSPHRASE` | ― | mod_auth_openidc の Cookie / state 暗号化キー |
| `DEMO_USER_PASSWORD` | ― | テストユーザー `demo` のパスワード |
| `KEYCLOAK_ADMIN` / `KEYCLOAK_ADMIN_PASSWORD` | ― | Keycloak 初期管理者 |
| `POSTGRES_DB` / `POSTGRES_USER` / `POSTGRES_PASSWORD` | ― | DB 接続 |
| `HTTP_PORT` / `HTTPS_PORT` | `80` / `443` | ホスト側の公開ポート |

---

## 7. セキュリティ上の考慮事項

| No | 項目 | 内容 |
|---|---|---|
| S-1 | 同一オリジン共有のリスク | ダミーアプリと Keycloak は同一オリジンのため、**ダミーアプリに XSS があると Keycloak のログイン画面・管理コンソールも同じオリジンで操作され得る**。アプリ側の出力エスケープと CSP を徹底すること。本番では管理コンソール（`/auth/admin/`）へのアクセス元制限を推奨する。 |
| S-2 | クリックジャッキング | Keycloak は `frame-ancestors 'self'` を維持しており、他オリジンからの埋め込みは引き続き拒否される。 |
| S-3 | postMessage | 親は `event.origin === location.origin` を確認し、送信側も宛先オリジンを明示する。 |
| S-4 | ヘッダー偽装 | `OIDC_CLAIM_*` は `/app/protected/*` でのみ信頼する（5.4）。 |
| S-5 | 秘密情報 | クライアントシークレット・暗号化キー・パスワードは `.env` で管理し、リポジトリに含めない（`.gitignore` 済み）。 |
| S-6 | TLS / ローカル CA | ローカル CA は名前制約（`nameConstraints=permitted;DNS:example.com`）により `example.com` 以外の証明書を発行できない。ただし CA を信頼した端末では、`apache/certs/ca.key` を持つ者が `example.com` の証明書を発行できるため、`ca.key` は厳重に管理する（`.gitignore` 済み）。本番では正規証明書に差し替える。 |
| S-7 | トークン | トークンはブラウザに渡さず、Apache のサーバ側セッションに保持する。アクセストークンは Docker ネットワーク内でのみ dummy-app に渡し、dummy-app はそれをログやレスポンスに出力しない。 |
| S-9 | パスキーの登録・削除 | 削除は Keycloak の確認画面を経由し、前回の認証から `max_auth_age` を過ぎていれば再認証を求める。アプリは管理者権限を持たず、本人のアクセストークンでの参照のみ行う。 |
| S-10 | AIA の起動 URL | U-12 は第三者のサイトからでも開始できるが、実行されるのはログイン中の本人による Keycloak 画面上の操作のみで、削除にも確認画面を挟む。`target_link_uri` は mod_auth_openidc が自ホストに限定する。 |
| S-8 | パスキー | 秘密鍵は認証器内に保持され、サーバーには公開鍵のみ保存される。RP ID（`example.com`）に紐付くため、他ドメインのフィッシングサイトでは使えない。 |

---

## 8. 制約事項・運用上の注意

- `OIDCSessionType server-cache`（共有メモリ）のため、**Apache の再起動で RP セッションは失われ**、再ログインが必要になる（Keycloak 側のセッションが残っていればパスワード入力は省略される）。Apache を冗長化する場合は Redis 等のキャッシュに変更する。
- `HTTPS_PORT` を 443 以外にする場合は、`PUBLIC_BASE_URL` にポートを含め（例 `https://example.com:8443`）、`apache/keycloak-proxy.conf` の `X-Forwarded-Port` と 80→443 のリダイレクト先も合わせて変更する。
- `example.com` は名前解決のため、ブラウザを動かす OS の hosts ファイルに `127.0.0.1 example.com` を登録して利用する。コンテナ間通信（バックチャネル）は `keycloak:8080` を使うため、コンテナ内での `example.com` の名前解決は不要。
- ホスト名を変更する場合は、`PUBLIC_BASE_URL` と `apache/keycloak-proxy.conf` の `ServerName` / リダイレクト先を一致させ、`apache/gen-certs.sh <新ホスト名>` で証明書を作り直す（CA の名前制約もホスト名ごとのため、`apache/certs/` を削除してから実行し、新しい `ca.crt` を信頼させ直す）。登録済みのパスキーは RP ID が変わるため使えなくなる。
- パスキーを使う端末では、`apache/certs/ca.crt` を OS（Firefox は独自ストア）の信頼されたルート証明機関に登録する必要がある。サーバー証明書の有効期限は 397 日で、`apache/gen-certs.sh` の再実行で CA を変えずに再発行できる。
- demo レルムのログイン画面（パスキー登録画面を含む）は英語表示。日本語化する場合は demo レルムの国際化を有効にする。
- レルムのインポートは初回のみ反映される（既存レルムは上書きしない）。レルム定義を変更した場合は、管理コンソールで変更するか、レルムを削除してから再起動する。
- v1.1 以前の環境では、`demo` ユーザーに `default-roles-demo` が付与されておらず、マイページの一覧取得が 502 になる。管理コンソールでユーザーの「ロールマッピング」に `default-roles-demo` を割り当てるか、`docker compose down -v` で作り直す。
- パスキーの登録・削除を繰り返すテストでは、実際の端末に無効なパスキーがたまる（UC-6）。Chrome / Edge の DevTools の WebAuthn パネル（More tools → WebAuthn）で仮想認証器（Protocol：ctap2、Transport：internal、resident keys / user verification 対応）を使うと、端末を汚さずに試せる。DevTools を閉じると仮想認証器ごと消える。
- Keycloak 26.0 → 26.8.1 の更新では、起動時に DB スキーマが自動マイグレーションされる。ロールバックに備え、更新前に DB をバックアップすること。
