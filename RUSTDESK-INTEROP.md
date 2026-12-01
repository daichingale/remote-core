# RustDeskとのネイティブ互換

基準は、このPCの導入済みクライアントと同じ[RustDesk 1.4.9](https://github.com/rustdesk/rustdesk/tree/1.4.9)です。公開ソースを `6c578292e8ebbbec708b76986ba8c4bc7c509747`、通信ライブラリを `7e1c392c62d39c364127307cd408421dd5f8cfb0` に固定し、Rustワークスペースのメタデータを読み込めることを確認しました。上流のソースは別の作業フォルダーにあり、Remote Coreのリポジトリには取り込んでいません。

## 二つの接続経路

Remote Core同士は現在のTLSセッションを使います。RustDeskに接続する経路では、上流エンジンに機器の発見、接続、認証、接続許可、画面と操作メッセージを任せる方針です。RustDeskの[クライアント](https://github.com/rustdesk/rustdesk/blob/1.4.9/src/client.rs)と[サーバー側のセッション](https://github.com/rustdesk/rustdesk/blob/1.4.9/src/server/connection.rs)は、それぞれ暗号化された通信と独自のログイン・映像メッセージを扱います。Remote CoreでH.264を選べることと、RustDeskの接続プロトコルに対応することは別の確認項目です。

「RustDeskで開く」機能では既存クライアントを外部で起動します。ネイティブ互換の合格条件は、Remote Coreの互換エンジンから既存RustDeskホストへの接続と、既存RustDeskクライアントから互換エンジンへの接続をそれぞれ成立させ、相手の接続許可と操作権限の拒否も確認することです。

## ビルドの現状

ソースを固定して作業用フォルダーにRust 1.75、libclang 15、vcpkgの公式指定版とWindows用依存を用意しました。未変更のRustDesk 1.4.9は `cargo check --lib --locked --offline` が成功しました。グローバルのRustや既存のRustDeskは変えていません。[RustDeskのWindowsビルド手順](https://rustdesk.com/docs/en/dev/build/windows/)

隔離コピーの `RemoteCoreLab` は、設定とログを実行ファイルの隣に保存し、IPC名を既存RustDeskと分離します。初期の接続先検索はループバックです。`prepare_native_source.py` は、固定したソースの別コピーにだけこの差分を適用するためのツールです。上流のソースを組み込む場合は、構成と配布方法が決まった段階で[上流のライセンス](https://github.com/rustdesk/rustdesk/blob/1.4.9/LICENCE)を確認します。

互換エンジンは `cargo build --bin rustdesk --locked --offline` でWindows x64のビルドに成功しました。実行ファイルと隣に置いた `sciter.dll`、`src/ui` の画面ファイルを `python -m native_manifest RemoteCoreLab.exe engine.json` で検証し、ハッシュを記録します。`python -m native_engine engine.json --probe` で設定フォルダーとIPC名を確認します。Remote Coreの `host` / `view` に `--native-engine engine.json` を追加すると、隔離したエンジンを起動する操作が表示されます。[RustDeskの直接IP接続設定](https://rustdesk.com/docs/en/self-host/client-configuration/advanced-settings/#direct-server)

同じPCで、隔離したホストとクライアントを別プロセスとして起動し、ポートをループバックだけに限定して直接接続を試しました。上流のセッション処理がホストの同意待ちに到達したことを確認しました。テストでは同意を与えていないため、画像・入力は交換していません。別々のWindows PCと未変更のRustDeskクライアントを使う双方向の相互接続、共有開始後の画面と操作は未検証です。
