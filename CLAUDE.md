# edgex-nukadoko

自宅の糠床を題材に EdgeX Foundry を試す個人プロジェクト。概要と使い方は `README.md` を参照。

## 作業記録

あとで記事にまとめるので、作業のたびに `docs/worklog.md` に追記する。

- 実行したコマンドと、出力の要点をそのまま残す。
- うまくいかなかったことと、その原因・直し方を省かない。
- 確かめたことと推測を分けて書く。
- 記事で使えそうな気づきは「気づき」として書く。

## 環境

- EdgeX 本体の構成は `../edgex-compose`(`palau` ブランチ、v4.0.2)。このリポジトリには自分で書いたものだけを置く。
- ラズパイは `ssh h8gi@pi01.local`(Raspberry Pi 5 4GB、Raspberry Pi OS Lite 64 ビット)。`sudo` にはパスワードが要る。
- 参考資料の PDF は第三者の著作物なので git に含めない(`docs/references/README.md` に取得元の一覧)。
