package com.localbox.app;

import android.app.Activity;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.MediaStore;
import android.util.Base64;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.view.WindowInsetsController;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.LinearLayout;
import android.widget.Toast;

import androidx.webkit.WebViewAssetLoader;

import java.io.File;
import java.io.FileOutputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;

public class MainActivity extends Activity {
    private static final int REQ_FILE_CHOOSER = 1001;
    private static final String ASSET_HOST = "appassets.androidplatform.net";
    private static final String ENTRY_URL = "https://" + ASSET_HOST + "/assets/public/index.html";
    private static final int DARK_BG_COLOR = 0xFF111214;
    private static final int LIGHT_BG_COLOR = 0xFFF5F6F8;

    private LinearLayout rootLayout;
    private WebView webView;
    private ValueCallback<Uri[]> filePathCallback;
    private long lastBackPressMs = 0L;
    private final Map<String, SaveSession> saveSessions = new ConcurrentHashMap<>();

    private static final class SaveSession {
        final OutputStream out;
        final String displayName;
        final Uri mediaUri;
        final File legacyFile;

        SaveSession(OutputStream out, String displayName, Uri mediaUri, File legacyFile) {
            this.out = out;
            this.displayName = displayName;
            this.mediaUri = mediaUri;
            this.legacyFile = legacyFile;
        }
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        rootLayout = new LinearLayout(this);
        rootLayout.setOrientation(LinearLayout.VERTICAL);
        rootLayout.setFitsSystemWindows(true);
        rootLayout.setBackgroundColor(DARK_BG_COLOR);

        webView = new WebView(this);
        webView.setBackgroundColor(DARK_BG_COLOR);
        rootLayout.addView(webView, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT
        ));
        setContentView(rootLayout);

        final WebViewAssetLoader assetLoader = new WebViewAssetLoader.Builder()
                .addPathHandler("/assets/", new WebViewAssetLoader.AssetsPathHandler(this))
                .build();

        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(true);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setSupportZoom(false);

        webView.addJavascriptInterface(new AndroidBridge(), "LocalBoxAndroid");

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                return assetLoader.shouldInterceptRequest(request.getUrl());
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                if (uri != null && "https".equals(uri.getScheme()) && ASSET_HOST.equals(uri.getHost())) {
                    return false;
                }
                if (uri != null && ("http".equals(uri.getScheme()) || "https".equals(uri.getScheme()))) {
                    openInBrowser(uri);
                }
                return true;
            }
        });

        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(
                    WebView view,
                    ValueCallback<Uri[]> callback,
                    FileChooserParams params
            ) {
                if (filePathCallback != null) {
                    filePathCallback.onReceiveValue(null);
                }
                filePathCallback = callback;

                Intent intent = new Intent(Intent.ACTION_GET_CONTENT);
                intent.addCategory(Intent.CATEGORY_OPENABLE);

                List<String> validMimes = new ArrayList<>();
                boolean forceAnyMime = false;
                if (params != null && params.getAcceptTypes() != null) {
                    for (String t : params.getAcceptTypes()) {
                        if (t == null) {
                            continue;
                        }
                        String trimmed = t.trim().toLowerCase();
                        if ("application/json".equals(trimmed) || "*/*".equals(trimmed)) {
                            // 部分安卓文件管理器对 application/json 过滤过严导致备份文件灰显不可选，统一放开 */*
                            forceAnyMime = true;
                        } else if (trimmed.contains("/")) {
                            validMimes.add(trimmed);
                        }
                    }
                }
                if (!forceAnyMime && validMimes.size() == 1) {
                    intent.setType(validMimes.get(0));
                } else {
                    intent.setType("*/*");
                    if (!forceAnyMime && validMimes.size() > 1) {
                        intent.putExtra(Intent.EXTRA_MIME_TYPES, validMimes.toArray(new String[0]));
                    }
                }
                if (params != null && params.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE) {
                    intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                }

                try {
                    startActivityForResult(Intent.createChooser(intent, "选择文件"), REQ_FILE_CHOOSER);
                    return true;
                } catch (Exception e) {
                    filePathCallback = null;
                    return false;
                }
            }
        });

        webView.loadUrl(ENTRY_URL);
    }

    @SuppressWarnings("deprecation")
    private void applySystemBarTheme(boolean isLight) {
        int bg = isLight ? LIGHT_BG_COLOR : DARK_BG_COLOR;
        if (rootLayout != null) {
            rootLayout.setBackgroundColor(bg);
        }
        if (webView != null) {
            webView.setBackgroundColor(bg);
        }
        Window window = getWindow();
        if (window == null) {
            return;
        }
        window.setStatusBarColor(bg);
        window.setNavigationBarColor(bg);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            WindowInsetsController ctrl = window.getInsetsController();
            if (ctrl != null) {
                int mask = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                        | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
                ctrl.setSystemBarsAppearance(isLight ? mask : 0, mask);
            }
        } else {
            View decor = window.getDecorView();
            int flags = decor.getSystemUiVisibility();
            if (isLight) {
                flags |= View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    flags |= View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
                }
            } else {
                flags &= ~View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    flags &= ~View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
                }
            }
            decor.setSystemUiVisibility(flags);
        }
    }

    private void openInBrowser(Uri uri) {
        try {
            Intent intent = new Intent(Intent.ACTION_VIEW, uri);
            startActivity(intent);
        } catch (Exception e) {
            Toast.makeText(this, "未找到可用的外部浏览器", Toast.LENGTH_SHORT).show();
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQ_FILE_CHOOSER && filePathCallback != null) {
            Uri[] results = null;
            if (resultCode == Activity.RESULT_OK && data != null) {
                ClipData clip = data.getClipData();
                if (clip != null && clip.getItemCount() > 0) {
                    results = new Uri[clip.getItemCount()];
                    for (int i = 0; i < clip.getItemCount(); i++) {
                        results[i] = clip.getItemAt(i).getUri();
                    }
                } else if (data.getData() != null) {
                    results = new Uri[]{data.getData()};
                }
            }
            filePathCallback.onReceiveValue(results);
            filePathCallback = null;
        }
    }

    @Override
    @SuppressWarnings("deprecation")
    public void onBackPressed() {
        if (webView == null) {
            finish();
            return;
        }
        webView.evaluateJavascript(
                "(function(){return typeof window.__localboxHandleBack==='function'?Boolean(window.__localboxHandleBack()):false;})()",
                value -> {
                    if ("true".equals(value)) {
                        return;
                    }
                    if (webView != null && webView.canGoBack()) {
                        webView.goBack();
                        return;
                    }
                    long now = System.currentTimeMillis();
                    if (now - lastBackPressMs < 2000L) {
                        finish();
                    } else {
                        lastBackPressMs = now;
                        Toast.makeText(MainActivity.this, "再按一次返回退出 LocalBox", Toast.LENGTH_SHORT).show();
                    }
                }
        );
    }

    @Override
    protected void onDestroy() {
        for (String id : new ArrayList<>(saveSessions.keySet())) {
            cleanupSession(id, true);
        }
        if (webView != null) {
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }

    private static String sanitizeName(String raw) {
        String name = raw == null ? "" : raw.trim();
        int slash = Math.max(name.lastIndexOf('/'), name.lastIndexOf('\\'));
        if (slash >= 0) {
            name = name.substring(slash + 1);
        }
        name = name.replaceAll("[<>:\"/\\\\|?*\\x00-\\x1f]", "_").trim();
        while (name.startsWith(".")) {
            name = name.substring(1);
        }
        if (name.isEmpty()) {
            name = "localbox_" + System.currentTimeMillis() + ".bin";
        }
        if (name.length() > 120) {
            name = name.substring(0, 120);
        }
        return name;
    }

    private void cleanupSession(String id, boolean deletePartial) {
        SaveSession s = saveSessions.remove(id);
        if (s == null) {
            return;
        }
        try {
            s.out.close();
        } catch (Exception ignored) {
        }
        if (deletePartial) {
            if (s.mediaUri != null) {
                try {
                    getContentResolver().delete(s.mediaUri, null, null);
                } catch (Exception ignored) {
                }
            } else if (s.legacyFile != null && s.legacyFile.exists()) {
                //noinspection ResultOfMethodCallIgnored
                s.legacyFile.delete();
            }
        }
    }

    private final class AndroidBridge {
        @JavascriptInterface
        public String getExportDirLabel() {
            return Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q
                    ? "Download/LocalBox/"
                    : "Android/data/com.localbox.app/files/Download/";
        }

        @JavascriptInterface
        public void setTheme(final boolean isLight) {
            runOnUiThread(() -> applySystemBarTheme(isLight));
        }

        @JavascriptInterface
        public String beginSave(String rawName, String mimeType) {
            String safeName = sanitizeName(rawName);
            String mime = mimeType == null ? "" : mimeType.trim();
            int semi = mime.indexOf(';');
            if (semi >= 0) {
                mime = mime.substring(0, semi).trim();
            }
            if (mime.isEmpty() || !mime.contains("/")) {
                mime = "application/octet-stream";
            }
            try {
                OutputStream out;
                Uri mediaUri = null;
                File legacyFile = null;

                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    ContentValues cv = new ContentValues();
                    cv.put(MediaStore.Downloads.DISPLAY_NAME, safeName);
                    cv.put(MediaStore.Downloads.MIME_TYPE, mime);
                    cv.put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/LocalBox");
                    cv.put(MediaStore.Downloads.IS_PENDING, 1);
                    ContentResolver resolver = getContentResolver();
                    mediaUri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, cv);
                    if (mediaUri == null) {
                        runOnUiThread(() -> Toast.makeText(MainActivity.this, "保存文件失败，请检查存储空间", Toast.LENGTH_SHORT).show());
                        return "";
                    }
                    out = resolver.openOutputStream(mediaUri);
                    if (out == null) {
                        resolver.delete(mediaUri, null, null);
                        runOnUiThread(() -> Toast.makeText(MainActivity.this, "保存文件失败，无法打开输出流", Toast.LENGTH_SHORT).show());
                        return "";
                    }
                } else {
                    File dir = getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
                    if (dir == null) {
                        dir = getFilesDir();
                    }
                    if (!dir.exists()) {
                        //noinspection ResultOfMethodCallIgnored
                        dir.mkdirs();
                    }
                    legacyFile = new File(dir, safeName);
                    out = new FileOutputStream(legacyFile);
                }

                String id = UUID.randomUUID().toString();
                saveSessions.put(id, new SaveSession(out, safeName, mediaUri, legacyFile));
                return id;
            } catch (Exception e) {
                runOnUiThread(() -> Toast.makeText(MainActivity.this, "保存文件失败，请检查存储空间", Toast.LENGTH_SHORT).show());
                return "";
            }
        }

        @JavascriptInterface
        public boolean writeChunk(String id, String base64Chunk) {
            SaveSession s = saveSessions.get(id);
            if (s == null || base64Chunk == null) {
                return false;
            }
            try {
                byte[] data = Base64.decode(base64Chunk, Base64.DEFAULT);
                s.out.write(data);
                return true;
            } catch (Exception e) {
                cleanupSession(id, true);
                runOnUiThread(() -> Toast.makeText(MainActivity.this, "写入文件失败，请重试", Toast.LENGTH_SHORT).show());
                return false;
            }
        }

        @JavascriptInterface
        public boolean finishSave(String id) {
            SaveSession s = saveSessions.remove(id);
            if (s == null) {
                return false;
            }
            try {
                s.out.flush();
                s.out.close();
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q && s.mediaUri != null) {
                    ContentValues done = new ContentValues();
                    done.put(MediaStore.Downloads.IS_PENDING, 0);
                    getContentResolver().update(s.mediaUri, done, null, null);
                }
                final String msg = Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q
                        ? ("已保存: Download/LocalBox/" + s.displayName)
                        : ("已保存至应用下载目录: " + s.displayName);
                runOnUiThread(() -> Toast.makeText(MainActivity.this, msg, Toast.LENGTH_SHORT).show());
                return true;
            } catch (Exception e) {
                if (s.mediaUri != null) {
                    try {
                        getContentResolver().delete(s.mediaUri, null, null);
                    } catch (Exception ignored) {
                    }
                } else if (s.legacyFile != null && s.legacyFile.exists()) {
                    //noinspection ResultOfMethodCallIgnored
                    s.legacyFile.delete();
                }
                runOnUiThread(() -> Toast.makeText(MainActivity.this, "完成保存失败，请重试", Toast.LENGTH_SHORT).show());
                return false;
            }
        }

        @JavascriptInterface
        public void abortSave(String id) {
            cleanupSession(id, true);
        }

        @JavascriptInterface
        public boolean copyText(final String text) {
            if (text == null) {
                return false;
            }
            runOnUiThread(() -> {
                ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
                if (cm != null) {
                    cm.setPrimaryClip(ClipData.newPlainText("LocalBox", text));
                }
            });
            return true;
        }

        @JavascriptInterface
        public void openExternal(final String url) {
            if (url != null && (url.startsWith("http://") || url.startsWith("https://"))) {
                runOnUiThread(() -> openInBrowser(Uri.parse(url)));
            }
        }
    }
}
