package cn.rixu.journal;

import android.app.*;
import java.io.*;
import android.util.Base64;
import android.net.Uri;
import android.app.usage.*;
import android.content.*;
import android.os.Bundle;
import android.provider.Settings;
import android.webkit.*;
import android.widget.FrameLayout;
import java.net.*;
import java.nio.charset.StandardCharsets;
import org.json.*;

public class Main extends Activity {
    private WebView view;
    private Updater updater;
    private SharedPreferences prefs;
    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        prefs = getSharedPreferences("journal", MODE_PRIVATE);
        updater = new Updater(this);
        view = new WebView(this);
        FrameLayout frame = new FrameLayout(this);
        frame.setFitsSystemWindows(true);
        frame.addView(view);
        setContentView(frame);
        view.getSettings().setJavaScriptEnabled(true);
        view.getSettings().setDomStorageEnabled(true); // Notion 配置/同步队列存 localStorage；密钥走原生 prefs/Keystore 加密
        view.getSettings().setAllowFileAccess(false);
        view.getSettings().setAllowContentAccess(false);
        view.getSettings().setBlockNetworkLoads(true);
        view.setWebChromeClient(new WebChromeClient(){
            @Override public boolean onShowFileChooser(WebView w, ValueCallback<Uri[]> cb, FileChooserParams args){
                if(picker!=null) picker.onReceiveValue(null);
                picker=cb;
                String[] types=args.getAcceptTypes();
                boolean json=false;
                if(types!=null)for(String t:types)if(t!=null&&t.contains("json"))json=true;
                Intent i=new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType(json?"*/*":"image/*");
                try {startActivityForResult(i,31);}
                catch(ActivityNotFoundException ex){picker=null;cb.onReceiveValue(null);}
                return true;
            }
        });
        view.setWebViewClient(new WebViewClient(){
            @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) { return true; }
        });
        view.addJavascriptInterface(new Bridge(),"Rixu");
        view.loadUrl("file:///android_asset/index.html");
    }
    private ValueCallback<Uri[]> picker;
    @Override protected void onActivityResult(int code,int result,Intent data){
        super.onActivityResult(code,result,data);
        if(code==31 && picker!=null){
            Uri uri=result==RESULT_OK && data!=null ? data.getData():null;
            picker.onReceiveValue(uri!=null && "content".equals(uri.getScheme()) ? new Uri[]{uri}:null);
            picker=null;
        }
    }
    @Override protected void onResume() {
        super.onResume();
        view.onResume();
        updater.resume();
        view.postDelayed(() -> updater.check(false), 3000);
        view.evaluateJavascript("window.refreshDiary && window.refreshDiary()",null);
    }
    @Override protected void onPause() {
        view.onPause();
        super.onPause();
    }
    @Override public void onDestroy() {updater.close();view.destroy();super.onDestroy();}
    public final class Bridge {
        private boolean scanning;
        @JavascriptInterface public synchronized void scanScreen() {
            if (scanning || !access()) return;
            scanning = true;
            new Thread(() -> {
                long end = now();
                JSONArray events = new JSONArray();
                boolean ok = false;
                try {
                    UsageEvents history = getSystemService(UsageStatsManager.class)
                        .queryEvents(end - 72L*3600000, end+1);
                    UsageEvents.Event event = new UsageEvents.Event();
                    while (history != null && history.hasNextEvent()) {
                        history.getNextEvent(event);
                        int type = event.getEventType();
                        // Only screen transitions leave the bridge. Zero breaks a session on reboot.
                        if (type == UsageEvents.Event.SCREEN_INTERACTIVE) events.put(event.getTimeStamp());
                        else if (type == UsageEvents.Event.SCREEN_NON_INTERACTIVE) events.put(-event.getTimeStamp());
                        else if (type == UsageEvents.Event.DEVICE_SHUTDOWN || type == UsageEvents.Event.DEVICE_STARTUP)
                            events.put(0);
                    }
                    ok = history != null;
                } catch (RuntimeException unavailable) { /* Keep existing records. */ }
                String payload = ok ? events.toString() : "null";
                synchronized (Bridge.this) { scanning = false; }
                runOnUiThread(() -> {
                    if (!isDestroyed() && !isFinishing() && access())
                        view.evaluateJavascript("window.onScreenHistory && window.onScreenHistory("+payload+","+end+")",null);
                });
            }, "RixuScreen").start();
        }
        @JavascriptInterface public void checkUpdate(){ runOnUiThread(() -> updater.check(true)); }
        @JavascriptInterface public boolean firstReview(){
            if(prefs.getBoolean("reviewPrompted",false))return false;
            prefs.edit().putBoolean("reviewPrompted",true).apply();
            return !access();
        }
        private String endpoint(String provider,String model){
            switch(provider){
                case "deepseek": if(model.equals("deepseek-flash"))return "https://api.deepseek.com/chat/completions";break;
                case "zhipu": if(model.equals("glm-4.6v-flash"))return "https://open.bigmodel.cn/api/paas/v4/chat/completions";break;
                case "google": if(model.equals("gemini-3.1-flash-lite"))return "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions";break;
                case "openai": if(model.equals("gpt-5.4-mini"))return "https://api.openai.com/v1/chat/completions";break;
            }
            throw new IllegalArgumentException();
        }
        private String slot(String provider){
            if(!provider.matches("deepseek|zhipu|google|openai"))throw new IllegalArgumentException();
            return provider.equals("deepseek")?"mealCipher":provider+"Cipher";
        }
        private javax.crypto.SecretKey secret(boolean create,String provider) throws Exception {
            String alias="rixu."+provider;
            java.security.KeyStore ks=java.security.KeyStore.getInstance("AndroidKeyStore");
            ks.load(null);
            if(!create || ks.containsAlias(alias))
                return (javax.crypto.SecretKey)ks.getKey(alias,null);
            javax.crypto.KeyGenerator g=javax.crypto.KeyGenerator.getInstance("AES","AndroidKeyStore");
            g.init(new android.security.keystore.KeyGenParameterSpec.Builder(alias,
                android.security.keystore.KeyProperties.PURPOSE_ENCRYPT |
                android.security.keystore.KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes("GCM").setEncryptionPaddings("NoPadding").setKeySize(256).build());
            return g.generateKey();
        }
        @JavascriptInterface public String activeProvider(){return prefs.getString("aiService","deepseek");}
        @JavascriptInterface public boolean hasProvider(String provider){
            try{return prefs.contains(slot(provider));}catch(Exception e){return false;}
        }
        @JavascriptInterface public boolean updateProvider(String provider,String action,String value){
            String field;
            try{field=slot(provider);}catch(Exception e){return false;}
            if("clear".equals(action))return prefs.edit().remove(field).commit();
            if("select".equals(action))return hasProvider(provider)&&prefs.edit().putString("aiService",provider).commit();
            if(!"save".equals(action))return false;
            if(!value.matches("[A-Za-z0-9._-]{8,256}"))return false;
            try{
                javax.crypto.Cipher c=javax.crypto.Cipher.getInstance("AES/GCM/NoPadding");
                c.init(javax.crypto.Cipher.ENCRYPT_MODE,secret(true,provider));
                String payload=Base64.encodeToString(c.getIV(),Base64.NO_WRAP)+"."+
                    Base64.encodeToString(c.doFinal(value.getBytes("UTF-8")),Base64.NO_WRAP);
                return prefs.edit().putString(field,payload).putString("aiService",provider).commit();
            }catch(Exception e){return false;}
        }
        private String savedKey(String provider) throws Exception {
            String[] parts=prefs.getString(slot(provider),"").split("[.]");
            javax.crypto.Cipher c=javax.crypto.Cipher.getInstance("AES/GCM/NoPadding");
            c.init(javax.crypto.Cipher.DECRYPT_MODE,secret(false,provider),
                new javax.crypto.spec.GCMParameterSpec(128,Base64.decode(parts[0],Base64.NO_WRAP)));
            return new String(c.doFinal(Base64.decode(parts[1],Base64.NO_WRAP)),"UTF-8");
        }

        @JavascriptInterface public void analyze(String provider,String key,String body,int requestId){
            new Thread(()->{
                javax.net.ssl.HttpsURLConnection c=null;
                int status=0;
                String encoded="";
                try {
                    byte[] data=body.getBytes("UTF-8");
                    if(data.length>8000000)throw new IOException();
                    String url=endpoint(provider,new org.json.JSONObject(body).getString("model"));
                    String token;
                    try {token=key.isEmpty()?savedKey(provider):key;}
                    catch(Exception unavailable){status=401;throw unavailable;}
                    if(!token.matches("[A-Za-z0-9._-]{8,256}"))throw new IOException();
                    c=(javax.net.ssl.HttpsURLConnection)new java.net.URL(url).openConnection();
                    c.setInstanceFollowRedirects(false);
                    c.setConnectTimeout(15000);
                    c.setReadTimeout(45000);
                    c.setRequestMethod("POST");
                    c.setRequestProperty("Authorization","Bearer "+token);
                    c.setRequestProperty("Content-Type","application/json");
                    c.setDoOutput(true);
                    c.setFixedLengthStreamingMode(data.length);
                    try(OutputStream out=c.getOutputStream()){out.write(data);}
                    status=c.getResponseCode();
                    if(status==200){
                        ByteArrayOutputStream buf=new ByteArrayOutputStream();
                        try(InputStream in=c.getInputStream()){
                            byte[] chunk=new byte[4096];
                            int n;
                            while((n=in.read(chunk))!=-1){
                                if(buf.size()+n>131072)throw new IOException();
                                buf.write(chunk,0,n);
                            }
                        }
                        String result=new org.json.JSONObject(buf.toString("UTF-8")).getJSONArray("choices")
                            .getJSONObject(0).getJSONObject("message").getString("content");
                        encoded=Base64.encodeToString(result.getBytes("UTF-8"),Base64.NO_WRAP);
                    }
                } catch(Exception e){if(status!=401)status=0;}
                finally {if(c!=null)c.disconnect();}
                String js="window.mealReply && window.mealReply("+requestId+","+status+",'"+encoded+"')";
                view.post(()->view.evaluateJavascript(js,null));
            }).start();
        }
        @JavascriptInterface public String order(){return prefs.getString("sport_order","[]");}
        @JavascriptInterface public boolean saveOrder(String s){return prefs.edit().putString("sport_order",s).commit();}
        @JavascriptInterface public String plans() {return prefs.getString("plans","{}");}
        @JavascriptInterface public boolean savePlans(String s) {return prefs.edit().putString("plans",s).commit();}
        @JavascriptInterface public String taskId() {return java.util.UUID.randomUUID().toString().replace("-","");}
        private File file(String id) throws IOException {
            if(id==null || !id.matches("[a-f0-9]{32}"))throw new IOException();
            return new File(getFilesDir(),id+".jpg");
        }
        @JavascriptInterface public String storePhoto(String s){
            String id=java.util.UUID.randomUUID().toString().replace("-","");
            try(FileOutputStream f=new FileOutputStream(file(id))){
                byte[] b=Base64.decode(s,Base64.NO_WRAP);
                if(b.length>1800000)throw new IOException();
                f.write(b);return id;
            } catch(Exception e){removePhoto(id);return "";}
        }
        @JavascriptInterface public String photo(String id){
            try(FileInputStream f=new FileInputStream(file(id))){
                byte[] b=new byte[(int)file(id).length()];
                new DataInputStream(f).readFully(b);
                return Base64.encodeToString(b,Base64.NO_WRAP);
            } catch(Exception e){return "";}
        }
        @JavascriptInterface public void removePhoto(String id){
            try{file(id).delete();}catch(Exception ignored){}
        }
        private boolean setCipher(String pref,String provider,String value){
            if(value.isEmpty())return prefs.edit().remove(pref).commit();
            if(!value.matches("[A-Za-z0-9._-]{8,256}"))return false;
            try{
                javax.crypto.Cipher c=javax.crypto.Cipher.getInstance("AES/GCM/NoPadding");
                c.init(javax.crypto.Cipher.ENCRYPT_MODE,secret(true,provider));
                String payload=Base64.encodeToString(c.getIV(),Base64.NO_WRAP)+"."+
                    Base64.encodeToString(c.doFinal(value.getBytes("UTF-8")),Base64.NO_WRAP);
                return prefs.edit().putString(pref,payload).commit();
            }catch(Exception e){return false;}
        }
        private String savedCipher(String pref,String provider) throws Exception {
            String[] parts=prefs.getString(pref,"").split("[.]");
            javax.crypto.Cipher c=javax.crypto.Cipher.getInstance("AES/GCM/NoPadding");
            c.init(javax.crypto.Cipher.DECRYPT_MODE,secret(false,provider),
                new javax.crypto.spec.GCMParameterSpec(128,Base64.decode(parts[0],Base64.NO_WRAP)));
            return new String(c.doFinal(Base64.decode(parts[1],Base64.NO_WRAP)),"UTF-8");
        }
        @JavascriptInterface public boolean hasNotionKey(){return prefs.contains("notionCipher");}
        @JavascriptInterface public boolean setNotionKey(String value){return setCipher("notionCipher","notion",value);}
        @JavascriptInterface public boolean exportData(String json,String name){
            // 导出到系统下载文件夹（MediaStore，无需存储权限）
            try{
                android.content.ContentValues v=new android.content.ContentValues();
                v.put(android.provider.MediaStore.Downloads.DISPLAY_NAME,name);
                v.put(android.provider.MediaStore.Downloads.MIME_TYPE,"application/json");
                v.put(android.provider.MediaStore.Downloads.RELATIVE_PATH,android.os.Environment.DIRECTORY_DOWNLOADS);
                Uri uri=getContentResolver().insert(android.provider.MediaStore.Downloads.EXTERNAL_CONTENT_URI,v);
                if(uri==null)return false;
                try(OutputStream os=getContentResolver().openOutputStream(uri)){
                    os.write(json.getBytes(StandardCharsets.UTF_8));
                }
                return true;
            }catch(Exception e){return false;}
        }
        @JavascriptInterface public void notion(String method,String path,String body,String cbId){
            // Notion 直连：原生 HTTPS 转发，Token 只从 Keystore 加密存储读取
            new Thread(() -> {
                String out="{\"status\":0,\"body\":{}}";
                try {
                    if(!path.matches("(databases/[0-9a-f-]{32,36}|pages(/[0-9a-f-]{32,36})?)")
                        || !(method.equals("GET")||method.equals("POST")||method.equals("PATCH")))
                        throw new IOException();
                    HttpURLConnection c=(HttpURLConnection)new URL(
                        "https://api.notion.com/v1/"+path).openConnection();
                    c.setRequestMethod(method);
                    c.setConnectTimeout(15000); c.setReadTimeout(30000);
                    c.setRequestProperty("Authorization","Bearer "+savedCipher("notionCipher","notion"));
                    c.setRequestProperty("Notion-Version","2025-09-03");
                    c.setRequestProperty("Content-Type","application/json");
                    if(!body.isEmpty()){
                        c.setDoOutput(true);
                        try(OutputStream os=c.getOutputStream()){os.write(body.getBytes(StandardCharsets.UTF_8));}
                    }
                    int status=c.getResponseCode();
                    InputStream in=status<400?c.getInputStream():c.getErrorStream();
                    String text="{}";
                    if(in!=null)try(ByteArrayOutputStream b=new ByteArrayOutputStream()){
                        byte[] buf=new byte[8192];int n;
                        while((n=in.read(buf))>0&&b.size()<1000000)b.write(buf,0,n);
                        text=b.toString("UTF-8");
                    }
                    out=new JSONObject().put("status",status)
                        .put("body",new JSONObject(text)).toString();
                } catch(Exception ignored) {}
                String js="window.__rixuCb&&window.__rixuCb["+JSONObject.quote(cbId)+"]("
                    +JSONObject.quote(out)+")";
                runOnUiThread(()->view.evaluateJavascript(js,null));
            }).start();
        }
        @JavascriptInterface public String read() {return prefs.getString("entries","{}");}
        @JavascriptInterface public boolean save(String s) {return prefs.edit().putString("entries",s).commit();}
        @JavascriptInterface public long now() {return System.currentTimeMillis();}
        @JavascriptInterface public boolean access() {
            try {
                AppOpsManager ops=getSystemService(AppOpsManager.class);
                return ops!=null && ops.checkOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS,android.os.Process.myUid(),getPackageName())==AppOpsManager.MODE_ALLOWED;
            } catch(RuntimeException unavailable) {
                return false;
            }
        }
        @JavascriptInterface public void permission() {
            runOnUiThread(()->{
                try {startActivity(new Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS));}
                catch(ActivityNotFoundException | SecurityException e) {android.widget.Toast.makeText(Main.this,"请在设置中搜索使用情况访问权限",1).show();}
            });
        }
        @JavascriptInterface public String review(long start) {
            long time=now(),end=Math.min(time,start+Review.WINDOW);
            if (!access() || time<start || time-start>48*3600000L) return "unknown";
            try {
                UsageEvents events=getSystemService(UsageStatsManager.class).queryEvents(start,end+1);
                if (events==null) return "unknown";
                Review r=new Review(start);
                UsageEvents.Event evt=new UsageEvents.Event();
                while(events.hasNextEvent()){
                    events.getNextEvent(evt);
                    int type=evt.getEventType();
                    if(type==UsageEvents.Event.DEVICE_SHUTDOWN || type==UsageEvents.Event.DEVICE_STARTUP) return "unknown";
                    if(type==UsageEvents.Event.SCREEN_NON_INTERACTIVE || type==UsageEvents.Event.SCREEN_INTERACTIVE)
                        r.change(evt.getTimeStamp(),type==UsageEvents.Event.SCREEN_INTERACTIVE);
                }
                return r.finish(end,time-start>=Review.WINDOW);
            } catch(RuntimeException ex){return "unknown";}
        }
    }
}
