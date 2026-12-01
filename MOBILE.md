# スマホでWindowsの画面を見る

iPhoneはSafari、AndroidはChromeで開きます。PCとスマホを同じTailscaleネットワークに参加させます。画面を見る機能で、共有するモニターはPCで選びます。

## PC側の設定

1. PCのPowerShellから `tailscale serve --bg --https=8443 http://127.0.0.1:49436` を実行します。`Serve is not enabled on your tailnet` と出た場合は、PowerShellに表示された有効化リンクをブラウザーで開き、管理権限のあるTailscaleアカウントで設定を有効にしてから同じコマンドを実行します。`Available within your tailnet` と表示されれば設定済みです。Tailscale Funnelは使用しません。ポート8443に既存の用途がある場合は、その設定を先に確認してください。
2. `Remote Core.exe` を開いて「スマホに画面を共有する」を押します。手順1で表示された `https://…ts.net:8443` を入力し、共有するモニターを選びます。「共有を開始」を押して確認します。
3. スマホのカメラで、PCに表示されたQRコードを読み取ります。表示されたリンクを開くとブラウザーで接続します。QRコードは2分間有効で、1回だけ使えます。カメラで読めない場合は、同じHTTPSアドレスを開き、PCに表示された招待コードを手入力できます。
4. 終わったらPCで「共有を停止」を押します。再接続するときはPCで新しい共有を始めます。

Remote CoreはPC内部の `127.0.0.1:49436` で接続を待ち受けます。スマホとPCの間の通信はTailscale ServeのHTTPSを使います。Serveの転送設定を外す場合は `tailscale serve --https=8443 off` を実行します。HTTPSを初めて有効にする際は、証明書の台帳に機器のDNS名が記録される場合があります。[TailscaleのHTTPSの説明](https://tailscale.com/docs/how-to/set-up-https-certificates)
