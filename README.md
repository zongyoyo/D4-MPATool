# D4-MPATool

FS8C MPA 的指令工具（Windows）：產生 TC 封包、解讀 TC 和 TM 封包，並透過 COM 送出指令、監控收發的資料。

作者：Zucknight

## 下載

到 [Releases](https://github.com/zongyoyo/D4-MPATool/releases/latest) 下載 zip，**整個解壓縮**後執行 `FS8C_MPA\FS8C_MPA.exe`，不需要安裝 Python（64 位元 Windows 10 以上）。exe 沒有數位簽章，第一次執行時 Windows 可能會跳出警告。

## 功能

- **產生封包**：14 個 TC 指令（ApID 0x10–0x1D），填好參數就會產生封包，可以複製或直接送出。
- **解讀封包**：貼上十六進位資料，列出每個 TC 指令或 TM 回傳的內容。Analog_SoH 的 40 個通道會換算成 V、mA、°C（C）。
- **監控**：選 COM 和包率後，逐條列出「時間 | 方向 | 內容 | 資料」。點一條 TM 就會打開解讀頁。預設是獨立視窗，按上方的「合併視窗」可以和產生／解讀封包左右並排在同一個視窗，中間的分隔線可以拖曳；再按一次就分開。
- **自動存檔**：連線後收發的每一條都會寫進 `log` 資料夾的 CSV（和 `FS8C_MPA` 資料夾放在一起），每次連線一個檔案，可以用 Excel 開。按「清除」不影響檔案。
- **回到待機**：連線後按一下就送出 MPA_Standby，不會再詢問。它只是送出指令，不能代替硬體斷電。
- **命令列版**：`mpa_tc encode <指令> 參數=值…`、`mpa_tc decode <十六進位>`、`mpa_tc channels`。

依據的規格是 FS8C TC v2.5.1 和 TM v2.5.3，規格檔不在這個 repo 裡。TM 有三點要注意：

- Digital_HK 的長度欄，規格是 0x46，韌體送 0x44，兩種都能解讀。
- HVPS TMP1、TMP2 顯示的是感測器電壓，規格沒有提供換算成溫度的公式。
- TMP112 的負溫度照晶片的二補數換算，比規格公式低 0.0625 °C。

## 產生 exe

需要 python.org 的 Python 3.12，以及 PATH 裡有 gcc（MinGW-w64）。不需要其他套件。

```powershell
py -3.12 build_exe.py
```

完成後執行 `FS8C_MPA\FS8C_MPA.exe`。整個 `FS8C_MPA` 資料夾可以複製到沒有安裝 Python 的電腦（64 位元 Windows 10 以上）。

## 測試

先執行過 `build_exe.py`（會一起產生 `mpa_tc.exe`），再執行：

```powershell
gcc -std=c99 -Wall -Wextra -o test_tc_codec.exe test_tc_codec.c tc_codec.c -lm; .\test_tc_codec.exe
py -3.12 test_mpa_tc.py
py -3.12 test_serial_port.py
py -3.12 test_mpa_tc_gui.py
```

## 檔案

| 檔案 | 內容 |
|---|---|
| `tc_codec.c` / `.h` | TC 編碼和解碼，C99，可以直接放進韌體 |
| `tm_codec.c` / `.h` | TM 解碼和數值換算，C99 |
| `mpa_tc.c` | 命令列程式 |
| `mpa_tc_gui.py` | 視窗介面；版本號在開頭的 `VERSION` |
| `serial_port.py` | COM 收發、把收到的資料切成封包 |
| `launcher.c`、`build_exe.py` | 產生 `FS8C_MPA` 資料夾 |
