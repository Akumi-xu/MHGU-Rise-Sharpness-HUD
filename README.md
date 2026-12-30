## [当前源码 / Current source · v1.1.2-Relink](relink/BUILD.md)

`rise-sharpness` · [源码 / Code](relink/01_plugins/sharpness_hud/runtime/sharp.c) · [构建说明 / Build guide](relink/BUILD.md)

本次更新仅同步 Relink 正式版源码和构建资料。安装包与 Release 保持原样，下方既有下载对应各自标注的版本。构建所需的游戏资源、工具链和私有输入请在本地准备。

This update adds the current Relink source and build notes only. Existing packages and releases retain their listed versions. Supply the required game assets, toolchain and private inputs locally.

---

# 崛起原生斩味条 · Rise Sharpness HUD for MHGU Recomp

[简体中文](#简体中文) · [English](#english)

## 简体中文

**v1.1.2-Recomp** 将《怪物猎人 崛起：曙光》的剑形斩味条和原版消耗、掉档、磨刀光效接入 MHGU 的原生任务 HUD。剑框采用 204∶42 的比例，色带在剑身内上下居中。本版上移了斩味条，为太刀开刃后的气刃槽留出间距。

[下载本地生成包](https://github.com/Akumi-xu/MHGU-Rise-Sharpness-HUD/releases/download/v1.1.2-Recomp/MHGU_Rise_Sharpness_Builder_v1.1.2-Recomp.zip) · [发布说明](https://github.com/Akumi-xu/MHGU-Rise-Sharpness-HUD/releases/tag/v1.1.2-Recomp)

### 安装与更新

1. 准备自己的 Switch 版《崛起：曙光》转储，使用包含 `re_chunk_000.pak` 和补丁 PAK 的 `romfs` 目录。准备 Recomp 游戏数据中的原版 `data/romfs/nativeNX`，里面有各语言的任务 ARC。
2. 解压生成包。在解压后的目录打开 PowerShell。测试环境为 Python 3.13，使用 NumPy 2.5.5、Pillow 13.0.0 和 zstandard 0.25.0。把下面的示例路径改成你的实际路径。

   ```powershell
   $RiseRomfs = 'D:\MyDumps\Rise\romfs'
   $GuNativeNX = 'D:\MHGURecomp\data\romfs\nativeNX'
   python rise_native_assets.py $RiseRomfs $GuNativeNX build/mod/romfs/nativeNX `
     --plugin plugin/rise_sharpness_native.nro `
     --package build/MHGU_Rise_Sharpness_v1.1.2-Recomp.zip
   ```

3. 退出游戏。把生成的 ZIP 里的 `MHGU_Rise_Sharpness` 文件夹整个放进 Recomp 的 `mods`，更新时整夹替换。安装前停用 `world-sharpness-gauge` 和其他覆盖同一斩味条或任务 HUD 布局的 MOD。
4. 卸载时把 `mods/MHGU_Rise_Sharpness` 文件夹移出 `mods`，然后重启游戏。

本版使用固定布局。若生成器报告找不到资源，核对《崛起》转储是否包含补丁 PAK，以及 GU 源目录是否直接包含 `chS`、`chT`、`eng`、`fre`、`ger`、`ita`、`spa`。这七种语言均有资源覆盖。

### 验证范围

Windows Recomp 0.18.1（Forge 2.0.0），1080p 和 720p。离线任务中检查了白刃、黄刃、红刃，并在黄刃时观察斩味消耗、掉档和磨刀。手机版 Recomp、Eden、Switch 和联机尚未验证。

### 从源码构建

使用包含 `rust-src` 的 Rust nightly、ARM GNU 工具链和 `cargo-mhgu-forge` 1.5.0。在仓库根目录运行以下命令，随后按安装步骤运行生成器，把 `--plugin` 改为自行构建的 `sharpness_hud.nro`。

```powershell
$env:CARGO_TARGET_ARMV7A_NONE_EABI_LINKER = (Get-Command arm-none-eabi-gcc).Source
$env:SHARPNESS_NATIVE = '1'
cargo forge build --release
python tools/check_relocations.py sharpness_hud.nro
```

## English

**v1.1.2-Recomp** brings the sword-shaped sharpness gauge and its original wear, tier-drop, and sharpening effects from Monster Hunter Rise: Sunbreak into MHGU’s native quest HUD. The frame uses the original 204:42 aspect ratio, with the color bands centered vertically inside the blade. This release raises the gauge to give the glowing Long Sword Spirit Gauge more room.

[Download the local builder](https://github.com/Akumi-xu/MHGU-Rise-Sharpness-HUD/releases/download/v1.1.2-Recomp/MHGU_Rise_Sharpness_Builder_v1.1.2-Recomp.zip) · [Release notes](https://github.com/Akumi-xu/MHGU-Rise-Sharpness-HUD/releases/tag/v1.1.2-Recomp)

### Install and update

1. Prepare your own Switch copy of Rise: Sunbreak dumped to a `romfs` directory containing `re_chunk_000.pak` and the patch PAKs. Use the original MHGU `data/romfs/nativeNX` directory from Recomp, including the localized quest ARCs.
2. Extract the builder ZIP and open PowerShell in the extracted folder. The tested environment uses Python 3.13 with NumPy 2.5.5, Pillow 13.0.0, and zstandard 0.25.0. Run the following commands after replacing both example paths.

   ```powershell
   $RiseRomfs = 'D:\MyDumps\Rise\romfs'
   $GuNativeNX = 'D:\MHGURecomp\data\romfs\nativeNX'
   python rise_native_assets.py $RiseRomfs $GuNativeNX build/mod/romfs/nativeNX `
     --plugin plugin/rise_sharpness_native.nro `
     --package build/MHGU_Rise_Sharpness_v1.1.2-Recomp.zip
   ```

3. Close the game. Copy the entire `MHGU_Rise_Sharpness` folder from the generated ZIP into Recomp’s `mods` directory. Replace that entire folder when updating. Disable `world-sharpness-gauge` and other mods that override the same gauge or quest HUD layout.
4. To uninstall, move `mods/MHGU_Rise_Sharpness` out of `mods` and restart the game.

The layout is fixed. If the builder reports missing resources, check the Rise patch PAKs and verify that the GU input directory directly contains `chS`, `chT`, `eng`, `fre`, `ger`, `ita`, and `spa`. The builder covers all seven languages.

### Tested compatibility

Windows Recomp 0.18.1 with Forge 2.0.0 at 1080p and 720p. Offline quest checks covered white, yellow, and red Spirit Gauge levels, with sharpness loss, tier drops, and sharpening checked at yellow. Mobile Recomp, Eden, Switch hardware, and multiplayer remain untested.

### Build from source

Use Rust nightly with `rust-src`, the ARM GNU Toolchain, and `cargo-mhgu-forge` 1.5.0. Run these commands from the repository root, then follow the install instructions and pass your built `sharpness_hud.nro` to `--plugin`.

```powershell
$env:CARGO_TARGET_ARMV7A_NONE_EABI_LINKER = (Get-Command arm-none-eabi-gcc).Source
$env:SHARPNESS_NATIVE = '1'
cargo forge build --release
python tools/check_relocations.py sharpness_hud.nro
```

## 致谢 · Credits

- 感谢 MHGU Recomp 与 Forge 项目。Thanks to the MHGU Recomp and Forge projects.
- 游戏素材归各自权利方所有。生成器从自己的本地转储读取素材。Game assets belong to their respective owners. The builder reads assets from your own local dumps.
- 开发过程中使用了 OpenAI Codex 辅助编写和验证。OpenAI Codex assisted with implementation and verification.
