# RustDeskとのネイティブ互換

基準は、このPCの導入済みクライアントと同じ[RustDesk 1.4.9](https://github.com/rustdesk/rustdesk/tree/1.4.9)です。公開ソースを `6c578292e8ebbbec708b76986ba8c4bc7c509747`、通信ライブラリを `7e1c392c62d39c364127307cd408421dd5f8cfb0` に固定し、Rustワークスペースのメタデータを読み込めることを確認しました。上流のソースは別の作業フォルダーにあり、Remote Coreのリポジトリには取り込んでいません。

## 二つの接続経路

Remote Core同士は現在のTLSセッションを使います。RustDeskに接続する経路では、上流エンジンに機器の発見、接続、認証、接続許可、画面と操作メッセージを任せる方針です。RustDeskの[クライアント](https://github.com/rustdesk/rustdesk/blob/1.4.9/src/client.rs)と[サーバー側のセッション](https://github.com/rustdesk/rustdesk/blob/1.4.9/src/server/connection.rs)は、それぞれ暗号化された通信と独自のログイン・映像メッセージを扱います。Remote CoreでH.264を選べることと、RustDeskの接続プロトコルに対応することは別の確認項目です。

「RustDeskで開く」機能では既存クライアントを外部で起動します。ネイティブ互換の合格条件は、Remote Coreの互換エンジンから既存RustDeskホストへの接続と、既存RustDeskクライアントから互換エンジンへの接続をそれぞれ成立させ、相手の接続許可と操作権限の拒否も確認することです。

## ビルドの現状

ソースを固定して `cargo metadata --no-deps --offline` は成功しました。`cargo check --offline --locked` は、固定された `hwcodec` ソースがローカルキャッシュにないため停止しました。Windowsの公式ビルド手順が指定するLLVMとvcpkgも、このPCの開発環境では見つかりませんでした。[RustDeskのWindowsビルド手順](https://rustdesk.com/docs/en/dev/build/windows/)

互換エンジンは、上流のビルドを作業領域で再現し、導入済みのRustDeskとは分離して検証します。上流のソースを組み込む場合は、構成と配布方法が決まった段階で[上流のライセンス](https://github.com/rustdesk/rustdesk/blob/1.4.9/LICENCE)を確認します。
