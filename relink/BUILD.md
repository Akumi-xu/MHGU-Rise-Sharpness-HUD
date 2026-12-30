# 崛起原生斩味条 / Rise Sharpness Gauge · 1.1.2

`rise-sharpness` · MHGU 1.4.0 · Relink Native ABI 17 (992 bytes) · Windows x64 / Android ARM64

## 中文

在 `relink/` 运行以下命令。正式版直接编译 `01_plugins/sharpness_hud/runtime/sharp.c`。Windows 使用 `RELINK_CC` 指定的 Clang 或 PATH 中的 `clang`，Android 使用 `.tools/android-ndk-r27c/` 内的 Windows 主机版 NDK。请把 `$sdk` 指向包含 `runtime/mod_native.h` 的 Relink SDK 根目录。用空目录分别作为资源输出 `$assets` 和原生构建输出 `$dest`。

若已有同版私有 `romfs/nativeNX/`，请将 `$assets` 指向该目录，从第二步开始。自行生成资源需要以下输入。

- `$dump` 指向自备 Switch 版《崛起：曙光》的 RomFS，包括基础 PAK 及补丁，须能找到剑框 GUI、HUD 和破损光效贴图。
- `$native` 指向 GU 1.4.0 的 `romfs/nativeNX/`，包含下列七种语言的任务 ARC。
- 安装 Python 的 `numpy`、`Pillow` 和 `zstandard`。在 `06_tools/appearance_studio/vendor/texwrite.py` 自备支持 DXT5 的 `encode_tex`。本地编码器采用岛子乐的贴图排列经验，未随源码分发。

## English

Run these commands from `relink/`. The release compiles `01_plugins/sharpness_hud/runtime/sharp.c` directly. Windows uses Clang from `RELINK_CC` or `clang` on PATH. Android uses the Windows-hosted NDK in `.tools/android-ndk-r27c/`. Point `$sdk` to the Relink SDK root containing `runtime/mod_native.h`. Choose separate empty directories for generated assets (`$assets`) and native outputs (`$dest`).

If you already have the matching private `romfs/nativeNX/` directory, set `$assets` to that path and start at step 2. To regenerate the assets, supply these inputs.

- `$dump` points to your Switch Rise/Sunbreak RomFS with the base PAK and patches containing the sharpness GUI, HUD and break-effect textures.
- `$native` points to your GU 1.4.0 `romfs/nativeNX/` with the quest archives for the seven languages below.
- Install `numpy`, `Pillow` and `zstandard`. Provide a DXT5-capable `encode_tex` in `06_tools/appearance_studio/vendor/texwrite.py`. The local encoder uses texture layout work by 岛子乐 and is excluded from this tree.

## 构建命令 / Build commands

1. 生成资源 / Generate assets

```powershell
python -B -X utf8 01_plugins/sharpness_hud/rise_native_assets.py $dump $native $assets
```

2. 编译两个平台 / Compile both targets

```powershell
python -B -X utf8 01_plugins/sharpness_hud/runtime/build.py $sdk $assets $dest
```

构建器从 `$assets` 读取以下九个文件。The builder reads these nine files from `$assets`.

- `<lang>/arc/quest_<lang>.arc` — `chS`, `chT`, `eng`, `fre`, `ger`, `ita`, `spa`
- `GUI/99_texture/RiseSharpness.tex`
- `GUI/99_texture/RiseSharpnessFX.tex`

`$dest/<platform>/runtime_mods/rise-sharpness/` 下的库和资源需配套启用。其他改动相同 HUD 节点的模块可能冲突。源码不含游戏素材或打包流程。本次仅做源码检查，未重建完整成品或复测游戏。

Use the library and resources together under `$dest/<platform>/runtime_mods/rise-sharpness/`. Other mods editing the same HUD nodes may conflict. Game assets and packaging are excluded. This snapshot received source checks only. The full release and in-game tests were not rerun.

## 格式参考 / Format references

- [Switch resource paths](https://github.com/Ekey/REE.PAK.Tool/blob/d22c15314e84eecd31480acfe692092c48043ac0/Projects/MHR_NSW_Release.list)
- [RE Engine GUI](https://github.com/alphazolam/RE-Engine-010-Templates/blob/master/RE_Engine_GUI.bt)
