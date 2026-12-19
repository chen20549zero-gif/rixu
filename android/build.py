"""Build with JDK 17+, Android SDK 35 and Python. Keep signing files private."""
import os, secrets, shutil, subprocess, zipfile
from pathlib import Path
root = Path(__file__).resolve().parent
out = Path(os.environ.get('RIXU_BUILD', root / 'build')).resolve()
sdk = Path(os.environ['ANDROID_HOME'])
tools = Path(os.environ.get('ANDROID_TOOLS', sdk / 'build-tools/35.0.0'))
jar = sdk / 'platforms/android-35/android.jar'
if not jar.exists():
    jar = sdk / 'android-35/android.jar'
jdk = Path(os.environ['JAVA_HOME']) / 'bin'
def run(*args):
    subprocess.run([str(x) for x in args],check=True,cwd=out)
for d in ['classes','dex','assets']:
    (out/d).mkdir(parents=True,exist_ok=True)
for asset in ('index.html','sport.js','sport.css'):
    shutil.copyfile(root.parent/asset,out/'assets'/asset)
run(jdk/'javac','-encoding','UTF-8','--release','8','-cp',jar,'-d','classes',root/'Main.java',root/'Review.java',root/'Updater.java',root/'UpdateProvider.java')
run(jdk/'java','-cp',tools/'lib/d8.jar','com.android.tools.r8.D8','--min-api','28','--lib',jar,'--output','dex',*list((out/'classes').rglob('*.class')))
run(tools/('aapt2.exe' if os.name=='nt' else 'aapt2'),'compile','--dir',root/'res','-o','res.zip')
run(tools/('aapt2.exe' if os.name=='nt' else 'aapt2'),'link','res.zip','-I',jar,'--manifest',root/'AndroidManifest.xml','-A','assets','-o','raw.apk')
with zipfile.ZipFile(out/'raw.apk','a') as z:
    z.write(out/'dex/classes.dex','classes.dex')
run(tools/('zipalign.exe' if os.name=='nt' else 'zipalign'),'-f','4','raw.apk','aligned.apk')
key=out/'release.p12'
pwd=out/'signing.local'
if not key.exists():
    pwd.write_text(secrets.token_hex(24),encoding='ascii')
    run(jdk/'keytool','-genkeypair','-storetype','PKCS12','-alias','rixu','-keyalg','RSA','-keysize','3072','-validity','10000','-keystore',key,'-storepass:file',pwd,'-dname','CN=Rixu')
sign=[jdk/'java','-jar',tools/'lib/apksigner.jar']
run(*sign,'sign','--ks',key,'--ks-pass','file:'+str(pwd),'--out','Rixu.apk','aligned.apk')
run(*sign,'verify','--verbose','Rixu.apk')


