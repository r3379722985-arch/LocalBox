package com.localbox.app;

import android.app.Activity;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.media.ExifInterface;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.MediaStore;
import android.provider.OpenableColumns;
import android.util.Base64;
import android.view.ViewGroup;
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

import com.google.mlkit.vision.common.InputImage;
import com.google.mlkit.vision.text.Text;
import com.google.mlkit.vision.text.TextRecognition;
import com.google.mlkit.vision.text.TextRecognizer;
import com.google.mlkit.vision.text.chinese.ChineseTextRecognizerOptions;

import org.json.JSONObject;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicReference;

public class MainActivity extends Activity {
    private static final int REQ_FILE_CHOOSER = 1001;
    private static final int MAX_SHARE_IMAGE_BYTES = 15 * 1024 * 1024;
    private static final int MAX_SHARE_PDF_BYTES = 30 * 1024 * 1024;
    private static final int MAX_OCR_IMAGE_BYTES = 15 * 1024 * 1024;
    private static final String ASSET_HOST = "appassets.androidplatform.net";
    private static final String ENTRY_URL = "https://" + ASSET_HOST + "/assets/public/index.html";

    private WebView webView;
    private ValueCallback<Uri[]> filePathCallback;
    private final Map<String, SaveSession> saveSessions = new ConcurrentHashMap<>();
    private final Map<String, byte[]> sharedPayloads = new ConcurrentHashMap<>();
    private final Map<String, ByteArrayOutputStream> ocrBuffers = new ConcurrentHashMap<>();
    private final Object ocrLock = new Object();
    private TextRecognizer textRecognizer;
    private volatile boolean pageReady = false;
    private final AtomicReference<String> pendingShareJson = new AtomicReference<>(null);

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

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setFitsSystemWindows(true);
        root.setBackgroundColor(0xFF111214);

        webView = new WebView(this);
        webView.setBackgroundColor(0xFF111214);
        root.addView(webView, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT
        ));
        setContentView(root);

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

            @Override
            public void onPageFinished(WebView view, String url) {
                super.onPageFinished(view, url);
                pageReady = true;
                flushPendingShare();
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
                        String trimmed = t.trim().toLowerCase(Locale.ROOT);
                        if ("application/json".equals(trimmed)
                                || "application/zip".equals(trimmed)
                                || ".zip".equals(trimmed)
                                || "*/*".equals(trimmed)) {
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

        handleIncomingIntent(getIntent());
        webView.loadUrl(ENTRY_URL);
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleIncomingIntent(intent);
    }

    private TextRecognizer getOcrRecognizer() {
        synchronized (ocrLock) {
            if (textRecognizer == null) {
                textRecognizer = TextRecognition.getClient(
                        new ChineseTextRecognizerOptions.Builder().build()
                );
            }
            return textRecognizer;
        }
    }

    private static String escapeJsJson(String json) {
        if (json == null) {
            return "null";
        }
        return json.replace(String.valueOf((char) 0x2028), "\\u2028")
                .replace(String.valueOf((char) 0x2029), "\\u2029");
    }

    private void emitOcrResult(final JSONObject payload) {
        final String json = escapeJsJson(payload.toString());
        runOnUiThread(() -> {
            if (webView != null && !isFinishing() && !isDestroyed()) {
                webView.evaluateJavascript("window.__onAndroidOcrResult && window.__onAndroidOcrResult(" + json + ");", null);
            }
        });
    }

    private void dispatchShareJson(final String json) {
        if (json == null || json.isEmpty()) {
            return;
        }
        pendingShareJson.set(json);
        if (pageReady) {
            flushPendingShare();
        }
    }

    private void flushPendingShare() {
        if (webView == null || isFinishing() || isDestroyed()) {
            return;
        }
        final String json = pendingShareJson.getAndSet(null);
        if (json == null) {
            return;
        }
        final String safeJson = escapeJsJson(json);
        runOnUiThread(() -> {
            if (webView != null && !isFinishing() && !isDestroyed()) {
                webView.evaluateJavascript("window.__onAndroidShare && window.__onAndroidShare(" + safeJson + ");", null);
            }
        });
    }

    private String queryDisplayName(Uri uri, String defaultExt) {
        String name = null;
        try (Cursor cursor = getContentResolver().query(uri, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (cursor != null && cursor.moveToFirst()) {
                int idx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                if (idx >= 0) {
                    name = cursor.getString(idx);
                }
            }
        } catch (Exception ignored) {
        }
        String fallbackExt = (defaultExt == null || defaultExt.isEmpty()) ? ".bin" : defaultExt;
        boolean hasName = name != null && !name.trim().isEmpty();
        return sanitizeName(hasName ? name : ("shared_" + System.currentTimeMillis() + fallbackExt));
    }

    private static String normalizeMime(String raw) {
        if (raw == null) {
            return "";
        }
        String m = raw.trim().toLowerCase(Locale.ROOT);
        int semi = m.indexOf(';');
        if (semi >= 0) {
            m = m.substring(0, semi).trim();
        }
        return m;
    }

    private void handleIncomingIntent(Intent intent) {
        if (intent == null || !Intent.ACTION_SEND.equals(intent.getAction())) {
            return;
        }
        String baseType = normalizeMime(intent.getType());
        if (baseType.isEmpty()) {
            return;
        }
        if ("text/plain".equals(baseType)) {
            String text = intent.getStringExtra(Intent.EXTRA_TEXT);
            if (text != null && !text.trim().isEmpty()) {
                if (text.length() > 200_000) {
                    text = text.substring(0, 200_000);
                }
                try {
                    JSONObject obj = new JSONObject();
                    obj.put("type", "text");
                    obj.put("text", text);
                    dispatchShareJson(obj.toString());
                } catch (Exception ignored) {
                }
            }
        } else if (baseType.startsWith("image/") || "application/pdf".equals(baseType)) {
            Uri uri = Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
                    ? intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri.class)
                    : intent.getParcelableExtra(Intent.EXTRA_STREAM);
            if (uri == null && intent.getClipData() != null && intent.getClipData().getItemCount() > 0) {
                uri = intent.getClipData().getItemAt(0).getUri();
            }
            if (uri == null) {
                return;
            }
            final Uri streamUri = uri;
            String resolved = "";
            try {
                resolved = normalizeMime(getContentResolver().getType(streamUri));
            } catch (Exception ignored) {
            }
            final boolean isPdf = "application/pdf".equals(baseType) || "application/pdf".equals(resolved);
            final int maxBytes = isPdf ? MAX_SHARE_PDF_BYTES : MAX_SHARE_IMAGE_BYTES;
            final String mime;
            if (!resolved.isEmpty() && !resolved.endsWith("/*")) {
                mime = resolved;
            } else if (!baseType.endsWith("/*")) {
                mime = baseType;
            } else {
                mime = isPdf ? "application/pdf" : "image/png";
            }
            final String defaultExt = isPdf ? ".pdf" : ".png";
            new Thread(() -> {
                try (InputStream is = getContentResolver().openInputStream(streamUri)) {
                    if (is == null) {
                        return;
                    }
                    ByteArrayOutputStream baos = new ByteArrayOutputStream();
                    byte[] buf = new byte[32768];
                    int total = 0;
                    int n;
                    while ((n = is.read(buf)) > 0) {
                        total += n;
                        if (total > maxBytes) {
                            final String limitMsg = isPdf ? "分享 PDF 超过 30MB 上限" : "分享图片超过 15MB 上限";
                            runOnUiThread(() -> Toast.makeText(MainActivity.this, limitMsg, Toast.LENGTH_SHORT).show());
                            return;
                        }
                        baos.write(buf, 0, n);
                    }
                    byte[] bytes = baos.toByteArray();
                    String id = UUID.randomUUID().toString();
                    sharedPayloads.clear();
                    sharedPayloads.put(id, bytes);

                    JSONObject obj = new JSONObject();
                    obj.put("type", isPdf ? "pdf" : "image");
                    obj.put("id", id);
                    obj.put("name", queryDisplayName(streamUri, defaultExt));
                    obj.put("mime", mime);
                    obj.put("size", bytes.length);
                    dispatchShareJson(obj.toString());
                } catch (Exception e) {
                    runOnUiThread(() -> Toast.makeText(MainActivity.this, "读取分享文件失败", Toast.LENGTH_SHORT).show());
                }
            }).start();
        }
    }

    private void openInBrowser(Uri uri) {
        try {
            Intent intent = new Intent(Intent.ACTION_VIEW, uri);
            startActivity(intent);
        } catch (Exception ignored) {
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
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }

    @Override
    protected void onDestroy() {
        sharedPayloads.clear();
        ocrBuffers.clear();
        synchronized (ocrLock) {
            if (textRecognizer != null) {
                try {
                    textRecognizer.close();
                } catch (Exception ignored) {
                }
                textRecognizer = null;
            }
        }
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
        while (name.startsWith(".") || name.startsWith(" ")) {
            name = name.substring(1);
        }
        while (name.endsWith(".") || name.endsWith(" ")) {
            name = name.substring(0, name.length() - 1);
        }
        if (name.isEmpty()) {
            name = "localbox_" + System.currentTimeMillis() + ".bin";
        }
        if (name.length() > 120) {
            int dot = name.lastIndexOf('.');
            if (dot > 0 && name.length() - dot <= 16) {
                String ext = name.substring(dot);
                name = name.substring(0, 120 - ext.length()) + ext;
            } else {
                name = name.substring(0, 120);
            }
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
                        return "";
                    }
                    out = resolver.openOutputStream(mediaUri);
                    if (out == null) {
                        resolver.delete(mediaUri, null, null);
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
                        : ("已保存: " + s.displayName);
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
        public String beginOcr() {
            ocrBuffers.clear();
            String id = UUID.randomUUID().toString();
            ocrBuffers.put(id, new ByteArrayOutputStream());
            return id;
        }

        @JavascriptInterface
        public boolean writeOcrChunk(String id, String base64Chunk) {
            ByteArrayOutputStream baos = ocrBuffers.get(id);
            if (baos == null || base64Chunk == null) {
                return false;
            }
            try {
                byte[] data = Base64.decode(base64Chunk, Base64.DEFAULT);
                if (baos.size() + data.length > MAX_OCR_IMAGE_BYTES) {
                    ocrBuffers.remove(id);
                    return false;
                }
                baos.write(data);
                return true;
            } catch (Exception e) {
                ocrBuffers.remove(id);
                return false;
            }
        }

        @JavascriptInterface
        public void abortOcr(String id) {
            if (id != null) {
                ocrBuffers.remove(id);
            }
        }

        @JavascriptInterface
        public boolean runOcr(String id) {
            final ByteArrayOutputStream baos = ocrBuffers.remove(id);
            if (baos == null) {
                return false;
            }
            final byte[] imgBytes = baos.toByteArray();
            if (imgBytes.length == 0) {
                return false;
            }
            new Thread(() -> {
                final long t0 = System.currentTimeMillis();
                Bitmap decoded = null;
                boolean handedOff = false;
                try {
                    BitmapFactory.Options bounds = new BitmapFactory.Options();
                    bounds.inJustDecodeBounds = true;
                    BitmapFactory.decodeByteArray(imgBytes, 0, imgBytes.length, bounds);
                    if (bounds.outWidth <= 0 || bounds.outHeight <= 0) {
                        JSONObject err = new JSONObject();
                        err.put("ok", false);
                        err.put("error", "无法解码图片格式");
                        emitOcrResult(err);
                        return;
                    }
                    int sample = 1;
                    while ((bounds.outWidth / sample) > 2400 || (bounds.outHeight / sample) > 2400) {
                        sample *= 2;
                    }
                    BitmapFactory.Options decOpts = new BitmapFactory.Options();
                    decOpts.inSampleSize = sample;
                    decoded = BitmapFactory.decodeByteArray(imgBytes, 0, imgBytes.length, decOpts);
                    if (decoded == null) {
                        JSONObject err = new JSONObject();
                        err.put("ok", false);
                        err.put("error", "图片解码失败或内存不足");
                        emitOcrResult(err);
                        return;
                    }
                    int rotationDegrees = 0;
                    try (ByteArrayInputStream exifIn = new ByteArrayInputStream(imgBytes)) {
                        ExifInterface exif = new ExifInterface(exifIn);
                        int orient = exif.getAttributeInt(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL);
                        if (orient == ExifInterface.ORIENTATION_ROTATE_90) {
                            rotationDegrees = 90;
                        } else if (orient == ExifInterface.ORIENTATION_ROTATE_180) {
                            rotationDegrees = 180;
                        } else if (orient == ExifInterface.ORIENTATION_ROTATE_270) {
                            rotationDegrees = 270;
                        }
                    } catch (Exception ignored) {
                    }
                    final Bitmap bmp = decoded;
                    InputImage image = InputImage.fromBitmap(bmp, rotationDegrees);
                    getOcrRecognizer().process(image)
                            .addOnSuccessListener(result -> {
                                if (!bmp.isRecycled()) {
                                    bmp.recycle();
                                }
                                try {
                                    int lineCount = 0;
                                    for (Text.TextBlock block : result.getTextBlocks()) {
                                        lineCount += block.getLines().size();
                                    }
                                    JSONObject ok = new JSONObject();
                                    ok.put("ok", true);
                                    ok.put("text", result.getText());
                                    ok.put("line_count", lineCount);
                                    ok.put("elapsed_ms", System.currentTimeMillis() - t0);
                                    emitOcrResult(ok);
                                } catch (Exception ex) {
                                    try {
                                        JSONObject err = new JSONObject();
                                        err.put("ok", false);
                                        err.put("error", "组装识别结果失败");
                                        emitOcrResult(err);
                                    } catch (Exception ignored) {
                                    }
                                }
                            })
                            .addOnFailureListener(e -> {
                                if (!bmp.isRecycled()) {
                                    bmp.recycle();
                                }
                                try {
                                    JSONObject err = new JSONObject();
                                    err.put("ok", false);
                                    err.put("error", e.getMessage() != null ? e.getMessage() : "ML Kit 识别失败");
                                    emitOcrResult(err);
                                } catch (Exception ignored) {
                                }
                            })
                            .addOnCanceledListener(() -> {
                                if (!bmp.isRecycled()) {
                                    bmp.recycle();
                                }
                                try {
                                    JSONObject err = new JSONObject();
                                    err.put("ok", false);
                                    err.put("error", "端侧 OCR 任务已取消");
                                    emitOcrResult(err);
                                } catch (Exception ignored) {
                                }
                            });
                    handedOff = true;
                } catch (Throwable e) {
                    try {
                        JSONObject err = new JSONObject();
                        err.put("ok", false);
                        err.put("error", e.getMessage() != null ? e.getMessage() : "端侧 OCR 异常");
                        emitOcrResult(err);
                    } catch (Exception ignored) {
                    }
                } finally {
                    if (!handedOff && decoded != null && !decoded.isRecycled()) {
                        decoded.recycle();
                    }
                }
            }).start();
            return true;
        }

        @JavascriptInterface
        public String readSharedChunk(String id, int offset, int length) {
            byte[] data = sharedPayloads.get(id);
            if (data == null || offset < 0 || offset >= data.length || length <= 0) {
                return "";
            }
            int len = Math.min(length, data.length - offset);
            return Base64.encodeToString(data, offset, len, Base64.NO_WRAP);
        }

        @JavascriptInterface
        public void releaseShared(String id) {
            if (id != null) {
                sharedPayloads.remove(id);
            }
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
