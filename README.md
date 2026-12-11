# Nest Gen 2 Chinese Localization & Self-Hosted Toolkit

Revive a discontinued 2nd-generation Google Nest Learning Thermostat (`Display-2.8`, stock firmware `5.9.4-5`) with:

- **Local Self-Hosted Control** via [NoLongerEvil-SelfHosted](https://github.com/codykociemba/NoLongerEvil-SelfHosted) (zero third-party IoT cloud) + warm Chinese Web Controller (**「我们的 Nest 控制器」**) with a Concise/Details eye-toggle and custom iPhone/macOS home-screen icons.
- **Native Simplified Chinese UI (`zh_CN`)**: Complete 1,685-key translation catalog + `fontTools` glyph-append builder using open-source Noto Sans SC (preserving 100% of Nest's original Latin typography and Private Use Area UI icons).
- **Zero-Assembly Declarative Customizer (`nest-config.json` + `scripts/nest_customize.py`)**: Toggle decimal marks (`.` vs `,`), date format (`12月11日` vs `12/11` vs stock), centered language menu, native Back button, and ICU language labels from a plain JSON file — automatically emitting a 2-second, SHA-256-verified SSH delta deployment script with `--rollback`.
- **NAND Backup & BCH4 ECC Tools**: Python BCH4 ECC bit-flip corrector and JFFS2 rootfs extractor for raw 256 MiB NAND (+ 8 MiB OOB = 264 MiB) backups dumped via `unfr0zen`.

> **Legal & Safety Notice**: This repository contains **only original scripts, configuration templates, localization JSON, and custom Web UI templates**. No proprietary Google/Nest firmware binaries, stock fonts (`AkkuratNest-*.ttf`), or personal NAND dumps are included. Bring your own Nest backup or stock `5.9.4-5` files locally under `private/` (gitignored). Modifying live thermostat flash carries risk — always pull a full raw NAND backup first and keep standby `mtd9 (root1)` untouched.

---

## How to Customize Without Touching ARM Assembly (以后怎么轻松二次修改？)

You never need `llvm-objdump` or raw ARM hex bytes to change how your Nest looks or behaves. Customization is split into **three simple layers**:

### Layer 1 — Edit Text or Web UI (Plain JSON / HTML, Zero Binary Patching)
- **Change any Chinese label on the Nest screen**: Edit [`data/zh_CN.json`](data/zh_CN.json) (plain key-value JSON) and re-run `scripts/build_resources.py` + `scripts/deploy_chinese_overlay.sh`.
- **Change the mobile/desktop Web Controller or icons**: Edit [`nle/webui/index.html`](nle/webui/index.html) and run `./nle/apply-webui.sh --server-dir /path/to/nolongerevil-server`.

### Layer 2 — Toggle Built-In Firmware Behavior via `nest-config.json` (Declarative Patcher)
Instead of manually editing assembly instructions, edit [`nest-config.json`](nest-config.json):

```json
{
  "languages": ["en_US", "zh_CN"],
  "icu_labels": {
    "zh": "简体中文",
    "en": "英文"
  },
  "decimal_mark": ".",
  "date_format": "zh_cn",
  "center_language_menu": true,
  "add_language_back_button": true,
  "language_back_label": "\ue011 返回"
}
```

Supported high-level options:
- `decimal_mark`: `"."` (`20.5°`) or `","` (stock European fallback `20,5°`)
- `date_format`:
  - `"zh_cn"` → `12月11日`, `12月11日 2026`, `周五 12月11日`, `2026.12.11` (leaves `en_US` untouched)
  - `"us_slash"` → `12/11`, `12/11/2026`, `周五 12/11`, `2026.12.11` (leaves `en_US` untouched)
  - `"stock"` → leaves stock date formatting untouched
- `center_language_menu`: `true` / `false` (vertically centers `Settings → Language`)
- `add_language_back_button`: `true` / `false` (adds a native `← 返回` / `← CANCEL` exit row)
- `icu_labels`: customize Chinese/English display names inside `libicudata.so.44.1` (auto-checked against the 22-byte UTF-16LE slot)

Generate patched outputs + an auto-generated **2-second SHA-256-guarded SSH delta deployer**:

```bash
python3 scripts/nest_customize.py \
  --config nest-config.json \
  --stock-root private/stock-j49-5.9.4-5 \
  --output-dir artifacts/custom-build

# Apply atomically over home Wi-Fi SSH (~2 seconds, full SHA-256 verified)
./artifacts/custom-build/deploy-delta.sh --host <NEST_LAN_IP> --identity private/nest_maint_rsa

# Instant one-command rollback to preserved stock originals
./artifacts/custom-build/deploy-delta.sh --host <NEST_LAN_IP> --identity private/nest_maint_rsa --rollback
```

> **Why declarative binary patching instead of `LD_PRELOAD` C hooks?**
> For exported functions in `libnlappcore.so` (such as `GetDecimalMarkFromLocale` / `GetDateFormatFlagsFromLocale`), you *could* alternatively write a tiny C shared library loaded via `LD_PRELOAD` — if you have the vintage 32-bit `arm-2008q3` cross-compiler handy. However, `LanguageLayer` inside `nlclient` uses internal non-exported calls that `LD_PRELOAD` cannot easily intercept. A declarative Python patcher covers **all three binaries** (`libicudata`, `libnlappcore`, `nlclient`), needs **zero cross-compiler**, validates every byte before touching flash, and auto-generates a tiny delta deploy script.

### Layer 3 — Self-Hosted NLE Backend & One-Time USB RAM Bootstrap
1. **Self-hosted server**: Clone [NoLongerEvil-SelfHosted](https://github.com/codykociemba/NoLongerEvil-SelfHosted), copy `nle/env.template` to `.env` with your host's LAN IP (`API_ORIGIN=http://<MAC_LAN_IP>:8000`), and optionally install `nle/com.local.nolongerevil.plist.template` as a macOS LaunchAgent.
2. **Apply warm Chinese Web UI**:
   ```bash
   ./nle/apply-webui.sh --server-dir /path/to/nolongerevil-server
   ./nle/create-mac-shortcut.sh --url http://<MAC_LAN_IP>:8082
   ```
3. **Build & boot one-time USB RAM installer** (never flashes stock `mtd0–mtd5` bootloaders or `mtd6/mtd8` kernels; only patches `mtd7` `root0` while leaving `mtd11 /media/user-config` untouched):
   ```bash
   ./nle/build-selfhosted-firmware.sh http://<MAC_LAN_IP>:8000
   ./nle/flash-gen2-custom.sh private/nle-firmware-gen2
   ```
4. **Deploy Chinese fonts & catalog over Wi-Fi SSH** (after snapping the Nest back onto the wall backplate):
   ```bash
   python3 -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   python3 scripts/build_resources.py \
     --stock-root private/stock-j49-5.9.4-5 \
     --chinese-font private/inputs/NotoSansSC-VF.ttf \
     --translations data/zh_CN.json \
     --output artifacts/full-zh-v1
   ./scripts/deploy_chinese_overlay.sh --host <NEST_LAN_IP> --identity private/nest_maint_rsa --artifact artifacts/full-zh-v1
   ```
5. **Lock down SSH once verified**:
   ```bash
   ./scripts/disable_nest_ssh.sh --host <NEST_LAN_IP> --identity private/nest_maint_rsa
   ```

---

## Repository Structure

```text
├── nest-config.json                 # Declarative switches (decimal, dates, menu centering, Back button)
├── data/
│   ├── zh_CN.json                   # Complete 1,685-key Simplified Chinese catalog
│   ├── catalog/                     # Split source catalog parts
│   └── locale_glyphs.txt            # Required CJK glyph set
├── scripts/
│   ├── nest_customize.py            # Zero-assembly config-driven customizer + auto delta deployer
│   ├── patch_nest_ui.py             # Parameterized libnlappcore.so & nlclient binary patcher
│   ├── patch_icu_zh.py              # Size-preserving libicudata.so.44.1 zh.res patcher
│   ├── build_resources.py           # fontTools Noto Sans SC glyph-append builder + validator
│   ├── j49_bch.py / j49_jffs2.py    # Raw 264 MiB NAND BCH4 ECC corrector & JFFS2 extractor
│   ├── deploy_*.sh / disable_nest_ssh.sh  # Atomic Wi-Fi SSH deploy, rollback & lockdown scripts
│   └── test_*.py                    # Unit tests
├── nle/
│   ├── webui/                       # Warm Chinese Web Controller ("我们的 Nest 控制器") & icons
│   ├── apply-webui.sh               # Install / restore custom Web UI into NoLongerEvil-SelfHosted
│   ├── build-selfhosted-firmware.sh # Build custom RAM-boot installer (Apple Silicon Rosetta 2 ready)
│   ├── flash-gen2-custom.sh         # Native C omap_loader DFU flash helper with retry
│   ├── create-mac-shortcut.sh       # Native macOS Dock .app shortcut generator
│   └── *.template                   # LaunchAgent & .env templates
└── third_party/unfr0zen/            # Attribution & license notices
```

## Running Tests

```bash
python3 -m unittest discover -s scripts -p 'test_*.py' -v
```

## Licensing

Original code, translations, scripts, and Web UI assets in this repository are licensed under the **MIT License** ([`LICENSE`](LICENSE)). The four BCH4 ECC / JFFS2 inspection modules derived from `unfr0zen` (`scripts/j49_bch.py`, `scripts/j49_jffs2.py`, `scripts/inspect_j49_ecc.py`, `scripts/test_j49_ecc.py`) remain licensed under **GPL-3.0-only** (see [`third_party/unfr0zen/NOTICE.md`](third_party/unfr0zen/NOTICE.md) and [`third_party/unfr0zen/LICENSE`](third_party/unfr0zen/LICENSE)).
