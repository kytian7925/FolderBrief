# FolderBrief

[![跨平台測試](https://github.com/kytian7925/FolderBrief/actions/workflows/verify.yml/badge.svg?branch=main)](https://github.com/kytian7925/FolderBrief/actions/workflows/verify.yml)
[![Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue)](LICENSE)

把工作資料夾整理成附有出處的 AI 交接文件。每則節錄都標出文字行、Word 段落、PDF 頁、投影片或 Excel 儲存格。若你有新舊兩版規格，FolderBrief 還能找出筆記和簡報中仍引用舊字句的位置。讀檔、比對、打包都在本機執行，使用時不需要 API 金鑰。

FolderBrief is a local CLI and Codex skill for turning a folder into a source-cited brief, finding copied wording from an old specification, and bundling the cited originals with a checksum manifest.

## 先看一筆結果

工作組把保存期限從 14 日改成 7 日，但交接資料夾裡還有三處舊引文。下表是隨附範例的實際結果，可以打開原件核對。[完整預覽](examples/交接預覽.md) · [六份範例原件](examples/交件)

| 待複核的位置 | 原件寫了甚麼 | 新版 Excel 的位置及內容 |
| --- | --- | --- |
| `README.md:L3` | 保存期限：14 日 | `'交件'!A2:B2` 保存期限：7 日 |
| `現場提醒.txt:L1-L2` | 跨兩行引用「核對完整名單」 | `'交件'!A4` 相近句改為「核對組別代碼」 |
| `說明會.pptx:S2.P2` | 提交方式：寄送附件 | `'交件'!A3:B3` 提交方式：填寫表單 |

同一份提醒的第 4 行寫「今日有 14 人值班」。它只會出現在普通節錄裡。比對依據是舊規則的字句，數字剛好相同不足以產生命中。

## 選擇下載方式

| 你想做的事 | 取得方式 | 包含甚麼 |
| --- | --- | --- |
| 在 Codex 中用 `$folderbrief` | [下載 skill ZIP](https://github.com/kytian7925/FolderBrief/releases/download/v1.0.0/folderbrief-skill-1.0.0.zip) | 可安裝的 `folderbrief/`、離線 PDF 讀取器、原始碼與授權 |
| 在終端執行、離線安裝或試用範例 | [下載完整 ZIP](https://github.com/kytian7925/FolderBrief/releases/download/v1.0.0/FolderBrief-1.0.0.zip) | 獨立 CLI、skill、離線 wheels、範例、測試和重建工具 |
| 整合到 Python 環境 | [取得 wheel 和校驗值](https://github.com/kytian7925/FolderBrief/releases/tag/v1.0.0) | Python console script，需安裝套件中宣告的依賴 |

以上三種方式都需要 Python 3.9 或以上。Git 工作目錄的自動掃描還需要可執行的 Git。GitHub 自動產生的 **Source code** 壓縮檔包含原始碼，離線讀取器和 wheels 放在上表的發行附件。

## 安裝 Codex skill

解壓獨立 skill ZIP，把裡面的 `folderbrief` 資料夾放入個人 skills 目錄。使用預設位置時，確認 `~/.codex/skills/folderbrief/SKILL.md` 存在。若已配置 `CODEX_HOME`，請使用該目錄下的 `skills`。如果已有同名版本，請先將舊版移到 skills 目錄外備份。重新開啟 Codex 對話，輸入以下任一請求。

```text
用 $folderbrief 把 ./工作資料 中提到「交件」的內容整理成 素材包.md，最多節錄 12 行，附來源位置。
```

```text
用 $folderbrief 掃描 ./examples/交件。舊規格是該資料夾的 舊版.xlsx，新規格是 新版.xlsx。列出每處舊引用及三方位置，產生 交接.zip 並核驗。
```

若只從 GitHub 複製 `skills/folderbrief/`，skill 也能使用 Python 原始碼。要讀取 PDF，請讓它使用安裝了專案依賴的 Python 環境。獨立 skill ZIP 已包括該依賴。

## 在終端試一次

解壓完整 ZIP，在含有 `folderbrief` 的目錄執行。Windows PowerShell 將 `python3 folderbrief` 換成 `py -3 .\folderbrief`。

```sh
python3 folderbrief --demo
python3 folderbrief examples/交件 --update examples/交件/舊版.xlsx examples/交件/新版.xlsx -o 交接.zip
python3 folderbrief --verify 交接.zip
```

第一個指令使用內建文字範例，會找到兩處舊引用。第二個使用上表的 Office/PDF 範例，輸出的 ZIP 裡有 `brief.md`、六份完整原件及 `manifest.json`。第三個會核對成員清單、大小和 SHA-256。

### 用自己的資料

```sh
python3 folderbrief "./工作資料" -q "交件" --lines 12 -o "素材包.md"
python3 folderbrief "./工作資料" --exclude "草稿/" --exclude "*.private.md" -o "索引.json"
python3 folderbrief "./工作資料" --update "./規格/舊版.docx" "./規格/新版.docx" --all-findings
```

| 格式 | 交付內容 | 使用時要留意 |
| --- | --- | --- |
| Markdown 或終端 | 可閱讀的節錄和來源位置 | `--lines` 只限制普通節錄。規格比對另有展示上限，`--all-findings` 可展開。 |
| JSON | 結構化引文、全部命中及讀取範圍 | `sources` 列出所有已讀檔名，包括沒有被節錄的檔案。 |
| 交接 ZIP | 報告、引用到的完整原件、明確指定的兩版規格及清單 | 原件可能含隱藏工作表、備註和文件屬性。分享前請核對成員。 |

工具可讀文字、常見程式碼、DOCX、XLSX、PPTX 和具有文字層的 PDF。掃描頁需先做 OCR。歷史引述、意譯及相似句仍需人工判斷。零命中時請先查看報告的「範圍」。[完整指令、格式與限制](使用說明.md)

## 檢查下載與建置來源

在發行頁下載 `SHA256SUMS.txt` 和三個對應附件。在同一目錄執行下列指令。只下載一項時，可用 `shasum -a 256 檔名` 或 PowerShell 的 `Get-FileHash 檔名 -Algorithm SHA256` 與清單逐項核對。

```sh
shasum -a 256 -c SHA256SUMS.txt
gh attestation verify folderbrief-skill-1.0.0.zip --repo kytian7925/FolderBrief
```

GitHub 建置證明可核對發行檔所屬的儲存庫、工作流程及來源提交。工具內的 `--verify` 用於你自己生成的**交接 ZIP**。兩種驗證的對象不同。[版本與附件](https://github.com/kytian7925/FolderBrief/releases/tag/v1.0.0) · [測試與建置紀錄](https://github.com/kytian7925/FolderBrief/actions/workflows/verify.yml)

## 從原始碼執行

在儲存庫根目錄建立虛擬環境後安裝專案。Windows 對應的 Python 路徑是 `.venv\Scripts\python.exe`。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/python folderbrief --demo
.venv/bin/python -m unittest discover -s tests -v
```

原始 CLI、讀取器和比對器在 `skills/folderbrief/scripts/`，打包檔案清單在 `tools/release-files.txt`。本專案以 Apache-2.0 授權。隨附的 pypdf 和 typing_extensions 各有自己的授權，本文隨發行附件提供。[專案授權](LICENSE) · [審閱紀錄](審閱紀錄.md)
