from pathlib import Path
import os, subprocess, shutil, sys

here = Path(__file__).resolve().parent
root = here.parents[2]
src, assets, dest = map(lambda arg: Path(arg).resolve(), sys.argv[1:4])
files = [Path(lang)/'arc'/f'quest_{lang}.arc' for lang in 'chS chT eng fre ger ita spa'.split()]
files += [Path('GUI/99_texture')/name for name in ['RiseSharpness.tex','RiseSharpnessFX.tex']]
for path in files:
    if not (assets/path).is_file():
        raise FileNotFoundError(assets/path)
for platform, lib, cc, flags in [
    ('Windows','sharp.dll',os.environ.get('RELINK_CC') or 'clang',[]),
    ('Android','libsharp.so',root/'.tools/android-ndk-r27c/toolchains/llvm/prebuilt/windows-x86_64/bin/clang.exe',
     ['--target=aarch64-linux-android29','-fPIC','-fvisibility=hidden','-Wl,-z,defs,-z,max-page-size=16384,-soname,libsharp.so'])
]:
    out = dest/platform/'runtime_mods/rise-sharpness'
    out.mkdir(parents=True,exist_ok=False)
    subprocess.run([cc,'-shared','-O2','-Wall','-Werror','-I',src/'runtime',here/'sharp.c',*flags,'-o',out/lib],check=True)
    for path in files:
        target = out/'romfs/nativeNX'/path
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(assets/path,target)
    (out/'mod.ini').write_text(f"""[mod]
id = rise-sharpness
version = 1.1.2
game = 1.4.0
kind = native
api = 1
native = {lib}
native_abi_min = 17
native_abi_max = 17
""",encoding='ascii')
