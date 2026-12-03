# FolderBrief

把活動簡報、Excel 表格、Word 和 PDF 放在電腦上的同一個資料夾，再告訴 Codex 你想找什麼。FolderBrief 會把相關原文整理成一份筆記，每段都標出它在哪份檔案、哪一頁，或 Excel 的哪個儲存格。你可以直接回去核對，也可以把筆記交給隊友看。

例如，你可以把下面這句貼進 Codex。

> 用 $folderbrief 幫我找「活動資料」資料夾裡提到「報名期限」的地方，整理成一份筆記，每段都告訴我出處。

**只給它資料夾也可以。** 它會從可讀的檔案裡挑選一些段落，做成一份概覽。整理好的是一份新筆記，原本的檔案都留在原位。[看看整理出來的筆記](examples/交接預覽.md)

## 活動改用表單，哪張投影片還叫大家寄附件？

你負責收活動資料。原本請大家寄附件，現在改成填表單。你已經更新 Excel，但明天就要開說明會，得確認簡報裡還有沒有舊說法。

把新、舊兩份 Excel 和說明會資料放在一起，告訴 FolderBrief 哪份是新版。下面是用隨附檔案實際跑出的一筆結果。

| 打開哪裡 | 那裡寫了什麼 |
| --- | --- |
| `說明會.pptx` 第 2 張投影片 | 提交方式：寄送附件 |
| `新版.xlsx` 的「交件」工作表，A3 到 B3 | 提交方式：填寫表單 |

你可以直接打開第 2 張投影片，決定怎麼改。同一份報告也找到工作筆記第 3 行還寫著「保存期限：14 日」，新版已改為 7 日。現場提醒裡還留著「核對完整名單」的舊句。提醒裡的「今日有 14 人值班」則保留在一般筆記中。[看完整結果](examples/交接預覽.md) · [打開六份範例檔案](examples/交件)

## 在 Codex 裡開始用

你的電腦需要 Python 3.9 或以上。用 Codex 時，下載 **skill ZIP** 即可。

1. [下載 FolderBrief 的 Codex skill](https://github.com/kytian7925/FolderBrief/releases/download/v1.0.1/folderbrief-skill-1.0.1.zip)，解壓後會看到一個叫 `folderbrief` 的資料夾。
2. 把整個 `folderbrief` 資料夾放進個人的 Codex skills 目錄。預設是個人主目錄下的 `.codex/skills/`，放好後會有 `.codex/skills/folderbrief/SKILL.md`。如果曾安裝舊版，可先把舊版移到別處備份。
3. 新開一個 Codex 對話，輸入「用 $folderbrief 跑一次內建範例（--demo），告訴我哪兩份文件還在用舊規則。」這一步會使用工具自備的資料。

要整理自己的檔案，在 Codex 開啟放有那些檔案的工作區，挑下面一句，把資料夾和檔名改成自己的。

**想把資料夾整理成筆記**

```text
用 $folderbrief 把「活動資料」資料夾整理成一份「活動筆記.md」，最多摘錄 12 行，標明每段出處。
```

**想知道哪些文件還在用舊規則**

```text
用 $folderbrief 檢查「活動資料」資料夾。裡面的「舊版.xlsx」是舊規則，「新版.xlsx」是新規則。請列出還在用舊說法的地方，告訴我該打開哪份檔案查看。
```

## 筆記和原檔，該分享哪個？

- **只想讓朋友或 AI 看挑出來的內容**，選文字筆記（`.md`）。裡面有摘錄和出處。
- **隊友還需要打開原檔核對**，請 FolderBrief 輸出交接 ZIP。裡面有筆記、被引用的完整原檔，以及你指定的新舊兩版文件。Excel 的隱藏工作表、文件備註也可能一起附上。
- **要讓另一個程式讀取結果**，可以選 JSON。它會列出全部比對結果，以及所有成功讀取的檔名。

Word、Excel、PowerPoint、文字檔及能選取文字的 PDF 都能用。掃描成圖片的頁面要先做文字辨識（OCR）。比對舊規則時，工具會找沿用舊字句的地方，換個說法表達的同一個意思仍需要人工閱讀。你可以在報告最後的「範圍」查看哪些檔案讀到了、哪些要另外處理。[完整使用說明](使用說明.md)

## 在終端試一次

也可以直接用命令列，不需要開啟 Codex。[下載含有範例的完整 ZIP](https://github.com/kytian7925/FolderBrief/releases/download/v1.0.1/FolderBrief-1.0.1.zip)，解壓後在看得到 `folderbrief` 的資料夾開啟終端。

```sh
python3 folderbrief --demo
```

這會用內建的文字範例，找出兩處舊說法。要重現上面「寄附件改為填表單」的例子，執行下面兩行。第一行產生包含六份原件的 `交接.zip`，第二行檢查包內檔案是否齊全、內容是否與清單相符。

```sh
python3 folderbrief examples/交件 --update examples/交件/舊版.xlsx examples/交件/新版.xlsx -o 交接.zip
python3 folderbrief --verify 交接.zip
```

Windows PowerShell 請將開頭的 `python3 folderbrief` 換成 `py -3 .\folderbrief`。

### 用自己的資料

```sh
python3 folderbrief "./活動資料" -q "報名期限" --lines 12 -o "報名筆記.md"
python3 folderbrief "./活動資料" --exclude "草稿/" --exclude "*.private.md" -o "索引.json"
python3 folderbrief "./活動資料" --update "./規格/舊版.docx" "./規格/新版.docx" --all-findings
```

`-q` 每次找一個字詞，`--lines` 控制一般筆記摘錄多少行。指定新舊規格時，舊字句的比對另外進行，可用 `--all-findings` 查看全部。讀檔、比對和打包都在本機執行。掃描 Git 專案還需要電腦上有 Git。

## 檢查下載與建置來源

在[正式版本頁](https://github.com/kytian7925/FolderBrief/releases/tag/v1.0.1)可取得獨立 skill、完整 ZIP、Python 安裝套件（wheel）和 `SHA256SUMS.txt`。如果要離線使用，完整 ZIP 已附好安裝套件及 PDF 讀取器。GitHub 自動產生的 **Source code** 壓縮檔提供開發用原始碼。

下載全部三個附件和校驗清單後，可在同一目錄核對檔案。下列第二行用 GitHub CLI 核對 skill 的建置來源。如果只下載了一個檔案，可用 `shasum -a 256 檔名`，或在 PowerShell 執行 `Get-FileHash 檔名 -Algorithm SHA256`，與清單逐項比對。

```sh
shasum -a 256 -c SHA256SUMS.txt
gh attestation verify folderbrief-skill-1.0.1.zip --repo kytian7925/FolderBrief
```

[![跨平台測試](https://github.com/kytian7925/FolderBrief/actions/workflows/verify.yml/badge.svg?branch=main)](https://github.com/kytian7925/FolderBrief/actions/workflows/verify.yml) · [1.0.0 審閱紀錄](審閱紀錄.md)

## 從原始碼執行

在儲存庫根目錄建立虛擬環境後安裝專案。Windows 對應的 Python 路徑是 `.venv\Scripts\python.exe`。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/python folderbrief --demo
.venv/bin/python -m unittest discover -s tests -v
```

若只複製 `skills/folderbrief/`，請使用已安裝專案依賴的 Python 來讀取 PDF。如果自訂了 `CODEX_HOME`，個人 skills 目錄在該目錄下的 `skills/`。

CLI、讀取器和比對程式在 `skills/folderbrief/scripts/`，發行檔案清單在 `tools/release-files.txt`。FolderBrief 採 Apache-2.0 授權，隨附的 pypdf、typing_extensions 沿用各自的授權。[專案授權](LICENSE)

FolderBrief is a local CLI and Codex skill that collects relevant passages from your files, shows where each one came from, and flags documents that still quote an older rule.
