package cn.rixu.journal;

import android.app.*;
import android.content.*;
import android.content.pm.*;
import android.net.Uri;
import android.provider.Settings;
import android.widget.Toast;
import java.io.*;
import java.net.*;
import java.security.MessageDigest;
import java.util.Arrays;
import org.json.JSONObject;

final class Updater {
    private static final String BASE = "https://github.com/chen20549zero-gif/rixu/releases/";
    private final Main app;
    private final SharedPreferences prefs;
    private final PackageInfo current;
    private final File apk;
    private boolean busy, waiting;
    private volatile boolean stopped, cancelled;
    private volatile HttpURLConnection active;
    private AlertDialog dialog;

    Updater(Main app) {
        this.app = app;
        prefs = app.getSharedPreferences("updates", Context.MODE_PRIVATE);
        apk = new File(app.getCacheDir(), "update.apk");
        try {
            current = app.getPackageManager().getPackageInfo(app.getPackageName(), PackageManager.GET_SIGNING_CERTIFICATES);
        } catch (PackageManager.NameNotFoundException impossible) { throw new IllegalStateException(impossible); }
    }

    private void toast(String message) {
        Toast.makeText(app, message, Toast.LENGTH_LONG).show();
    }

    void close() {
        stopped = true;
        if (dialog != null) dialog.dismiss();
        HttpURLConnection c = active;
        if (c != null) new Thread(c::disconnect).start();
    }

    private long fetch(String path, OutputStream out, long limit) throws Exception {
        URL url = new URL(BASE + path);
        for (int i=0; i<6 && !stopped && !cancelled; i++) {
            String host = url.getHost();
            if (!"https".equals(url.getProtocol()) || !(host.equals("github.com") || host.endsWith(".githubusercontent.com")))
                throw new IOException();
            HttpURLConnection c = (HttpURLConnection)url.openConnection();
            active = c;
            try {
                c.setInstanceFollowRedirects(false);
                c.setUseCaches(false);
                c.setConnectTimeout(10000);
                c.setReadTimeout(20000);
                int status = c.getResponseCode();
                if (status >= 300 && status < 400) {
                    url = new URL(url, c.getHeaderField("Location"));
                    continue;
                }
                if (status != 200) throw new IOException();
                try (InputStream in = c.getInputStream()) {
                    byte[] buf = new byte[16384];
                    long total = 0;
                    int n;
                    while ((n = in.read(buf)) != -1) {
                        total += n;
                        if (stopped || cancelled || total > limit) throw new IOException();
                        out.write(buf, 0, n);
                    }
                    return total;
                }
            } finally { c.disconnect(); active = null; }
        }
        throw new IOException();
    }

    void check(boolean manual) {
        if (stopped || !app.hasWindowFocus()) return;
        if (busy || waiting) { if (manual) toast("正在处理更新"); return; }
        long elapsed = System.currentTimeMillis() - prefs.getLong("checked",0);
        if (!manual && elapsed >= 0 && elapsed < 86400000L) return;
        busy = true;
        cancelled = false;
        prefs.edit().putLong("checked",System.currentTimeMillis()).apply();
        if (manual) toast("当前版本 " + current.versionName + "，正在检查更新…");
        new Thread(() -> {
            try {
                ByteArrayOutputStream data = new ByteArrayOutputStream();
                fetch("latest/download/update.json", data, 16384);
                JSONObject info = new JSONObject(data.toString("UTF-8"));
                long code = info.getLong("code");
                String version = info.getString("version");
                String hash = info.getString("sha256");
                if (!version.matches("[0-9]+([.][0-9]+){1,3}") || !hash.matches("[a-f0-9]{64}") || code < 1)
                    throw new IOException();
                app.runOnUiThread(() -> {
                    busy = false;
                    if (stopped || !app.hasWindowFocus()) return;
                    prefs.edit().putLong("checked",System.currentTimeMillis()).apply();
                    if (code <= current.getLongVersionCode()) {
                        if (manual) toast("当前版本 " + current.versionName + "，暂无更新");
                        return;
                    }
                    dialog = new AlertDialog.Builder(app).setTitle("日序 " + version + " 可更新")
                        .setMessage("当前版本 " + current.versionName + "。从 GitHub 下载后，系统将提示你确认覆盖安装。打卡记录会保留。")
                        .setNegativeButton("稍后",null)
                        .setPositiveButton("下载更新",(d,w) -> download(code,version,hash)).show();
                });
            } catch (Exception e) {
                app.runOnUiThread(() -> {
                    busy = false;
                    if (!stopped && manual) toast("无法获取更新，请检查 GitHub 连接或稍后重试");
                });
            }
        }).start();
    }

    private void download(long code, String version, String hash) {
        busy = true;
        dialog = new AlertDialog.Builder(app).setTitle("正在下载日序 " + version)
            .setMessage("下载完成后会验证安装包和签名").setCancelable(false)
            .setNegativeButton("取消",(d,w) -> {
                cancelled = true;
                HttpURLConnection c = active;
                if (c != null) new Thread(c::disconnect).start();
            }).show();
        AlertDialog progress = dialog;
        new Thread(() -> {
            String error = "下载失败，请检查网络并重试";
            try {
                MessageDigest digest = MessageDigest.getInstance("SHA-256");
                try (OutputStream out = new java.security.DigestOutputStream(new FileOutputStream(apk),digest)) {
                    fetch("download/v"+version+"/Rixu-"+version+".apk",out,64L*1024*1024);
                }
                error = "安装包校验失败，已停止更新";
                String actual = String.format(java.util.Locale.ROOT,"%064x",new java.math.BigInteger(1,digest.digest()));
                if (!hash.equals(actual)) throw new IOException();
                PackageInfo next = app.getPackageManager().getPackageArchiveInfo(apk.getPath(),PackageManager.GET_SIGNING_CERTIFICATES);
                if (next == null || !app.getPackageName().equals(next.packageName) ||
                    next.getLongVersionCode()!=code || code<=current.getLongVersionCode() || !version.equals(next.versionName) ||
                    !Arrays.equals(current.signingInfo.getApkContentsSigners(), next.signingInfo.getApkContentsSigners()))
                    throw new IOException();
                error = null;
            } catch (Exception e) { apk.delete(); }
            final String result = error;
            app.runOnUiThread(() -> {
                busy = false;
                if (stopped || cancelled || !progress.isShowing()) return;
                progress.dismiss();
                if (result != null) { toast(result); return; }
                dialog = new AlertDialog.Builder(app).setTitle("安装包验证通过")
                    .setMessage("确认后将打开系统安装界面。如需授权，请允许日序安装应用。")
                    .setNegativeButton("取消",null).setPositiveButton("继续安装",(d,w) -> install(true)).show();
            });
        }).start();
    }

    void resume() {
        if (waiting) { waiting = false; install(false); }
    }

    private void install(boolean ask) {
        try {
            if (!app.getPackageManager().canRequestPackageInstalls()) {
                if (!ask) { toast("未允许安装，更新已取消"); return; }
                waiting = true;
                app.startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:"+app.getPackageName())));
                return;
            }
            app.startActivity(new Intent(Intent.ACTION_VIEW)
                .setDataAndType(UpdateProvider.URI,"application/vnd.android.package-archive")
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION));
        } catch (RuntimeException e) { waiting = false; toast("无法打开安装界面，请检查系统安装权限"); }
    }
}
