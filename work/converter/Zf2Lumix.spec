from pathlib import Path
p=Path(SPECPATH)
a=Analysis([str(p/'app.py')],pathex=[str(p)],
 binaries=[(str(p/'encode_pana8'),'.')],
 datas=[(str(p/'assets'),'assets'),(str(p/'vendor'),'vendor'),(str(p/'licenses'),'licenses'),(str(p/'使用说明.html'),'.'),(str(p/'THIRD_PARTY_NOTICES.md'),'.')],
 hiddenimports=[],hookspath=[str(p)],hooksconfig={},runtime_hooks=[],
 excludes=['matplotlib','scipy','skimage','pandas','IPython','pytest'],noarchive=False)
pyz=PYZ(a.pure)
exe=EXE(pyz,a.scripts,[],exclude_binaries=True,name='Zf2Lumix',debug=False,bootloader_ignore_signals=False,strip=False,upx=False,console=False,target_arch='arm64',codesign_identity=None,entitlements_file=None)
coll=COLLECT(exe,a.binaries,a.datas,strip=False,upx=False,name='Zf2Lumix')
app=BUNDLE(coll,name='Zf2Lumix.app',icon=str(p/'assets/icon.icns'),bundle_identifier='local.jay.zf2lumix',
 info_plist={'CFBundleShortVersionString':'1.0.1','CFBundleVersion':'2','NSHighResolutionCapable':True,'LSMinimumSystemVersion':'13.0','ATSApplicationFontsPath':'assets/fonts',
 'CFBundleDocumentTypes':[{'CFBundleTypeName':'Nikon NEF','CFBundleTypeRole':'Viewer','LSHandlerRank':'Alternate','CFBundleTypeExtensions':['nef','NEF']}],
 'NSHumanReadableCopyright':'Zf2Lumix — local conversion utility'})
