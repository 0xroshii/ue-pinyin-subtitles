# Feasibility: what was measured, what blocks, what is only convention

Measured on 2026-12-25 on the Steam (Windows) builds installed on a SteamOS machine, read only.
Hogwarts Legacy build 26707981.

## Encryption and signing: neither game is blocked

| | Hogwarts Legacy | Final Fantasy VII Rebirth |
|---|---|---|
| `.pak` files | 7, all version 11 | about 50, all version 11 |
| `.pak` encrypted index | no (every file) | no (every file) |
| `.pak` encryption key GUID | all zero | all zero |
| `.pak` compression names | Zlib, Oodle | Zlib, Oodle |
| `.utoc` files | 8, version 3, block 1 MiB | 51, version 2, block 64 KiB |
| `.utoc` container flags | Compressed, Indexed (global: none) | Compressed, Indexed (global: none) |
| `.utoc` Encrypted / Signed | no / no | no / no |
| `.utoc` key GUID | all zero | all zero |
| `.sig` files | none | none |

No key is needed and the tool has no option to take one. Its readers refuse an encrypted pak or
container outright.

## Compression: Oodle

The text and fonts of both games are Oodle compressed. Neither game ships an `oo2core` DLL, and there
is no official free decoder. The tool uses [pyooz](https://pypi.org/project/pyooz/) 0.0.8, an open
source (GPL-3.0-or-later) implementation, installed by pip from PyPI as a ready-made wheel pinned by
SHA-256 (`requirements-oodle.txt`). It is not copied into this repository. It works without sudo.
Its output was checked by parsing the results: the Hogwarts tables and all 281 Final Fantasy text
files parse completely and rebuild byte for byte.

Only reading needs it. The override mods are written uncompressed.

## Text formats

- Hogwarts Legacy: `Phoenix/Content/Localization/WIN64/SUB-<lang>.bin` (subtitles, plus 243 letter,
  owl post, journal and quest entries) and `MAIN-<lang>.bin` (interface), inside
  `pakchunk0-WindowsNoEditor.pak`. Header `AVAFDICT 2.0`, then key/value records.
- Final Fantasy VII Rebirth: cooked UE 4.26 `EndTextResource` assets in
  `End/Content/Text/<lang>/*.uasset`, inside IoStore containers. No `.locres` is involved.

## The override

- Hogwarts Legacy: `Phoenix/Content/Paks/~mods/zz_PinyinSubtitles_P.pak`, holding a replacement
  `SUB-zhCN.bin`. `.bin` files are loose (not cooked assets), so a plain `.pak` can carry them.
  Community translation mods ship exactly this way, for example
  [Markismus/Hogwarts-Legacy-Dutch-text](https://github.com/Markismus/Hogwarts-Legacy-Dutch-text).
  That is their report, not something checked here.
- Final Fantasy VII Rebirth: `.utoc` + `.ucas` + an empty `.pak` in `End/Content/Paks/~mods/`.
  Cooked assets live in IoStore, so a `.pak` alone would not override them. Each replacement keeps the
  game's own chunk id. The same layout (made with `retoc pack-raw` and an empty V11 pak) is used by
  [Rob1ts/FF7-Rebirth-Traduccion-Fiel](https://github.com/Rob1ts/FF7-Rebirth-Traduccion-Fiel), whose
  author reports seeing the text in game. Not checked here.
- This tool writes its own container. It differs from retoc in two places the engine may or may not
  care about: the per-chunk hashes are SHA-1 (retoc uses BLAKE3) and the container id is derived with
  SHA-1 (retoc uses CityHash). The files read back correctly with this tool's reader only.

## Fonts

- Hogwarts Legacy: the subtitle widget (`UI_BP_Subtitle_Element`) uses the composite font
  `UI_FNT_Body`. For `zh-CN` it draws U+3000 to U+9FFF with `UI_TTF_SimplifiedChinese`. Everything
  else, so the Pinyin and English, uses `UI_TTF_HybridMedium`, which has no
  ǎ ǐ ǒ ǔ ǖ ǘ ǚ ǜ. The composite's fallback font `UI_TTF_AscenderUni` has all of them. That Unreal
  takes the missing letters from the fallback font is standard engine behavior, not observed here.
- Final Fantasy VII Rebirth: pre-drawn bitmap fonts `SystemFont{Small,Normal,Large}` (and 4K) under
  `End/Content/Menu/Resident/Font/CN/`. All 25 lower case tone vowels are in their glyph tables with a
  non-zero size. The atlas pictures were not inspected. No accented capitals exist, so a name that
  would start with one (for example Àilìsī) is written in lower case. Which of these fonts draws
  subtitles was not established; all six are checked.

## Voices

The Steam store lists no Chinese voice track for either game. Chinese is text only, so the subtitles
are read along with another spoken language. No extra Chinese download was needed for the text on
this install (`zhCN` / `CN` files were already there).

## Not tested

Nothing was run in either game. In particular: whether the override loads, how line breaks and long
rows look, and whether a game patch changes any of the above.
