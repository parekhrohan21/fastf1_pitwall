package uk.rohanparekh.pitwall;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.DownloadManager;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ApplicationInfo;
import android.graphics.Bitmap;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.webkit.CookieManager;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.URLUtil;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.TextView;
import android.widget.Toast;

/**
 * Android shell for the Pit Wall web app (issue #223).
 *
 * <p>It opens the GitHub Pages app (issue #224) unless the user points it at their own Pit Wall
 * dashboard. This activity shows the page full screen and adds what a browser tab would provide: downloads, full-screen video, the back button and a retry screen.
 * One of three views is visible at a time: the web page, the address form, or the error screen.
 */
public class MainActivity extends Activity {
    static final String ACTION_CHANGE_SERVER = "uk.rohanparekh.pitwall.CHANGE_SERVER";
    private static final String KEY_SERVER = "server";

    private FrameLayout root;
    private FrameLayout webHolder;
    private WebView web;
    private View loading;
    private View setup;
    private View error;
    private EditText address;
    private TextView setupMessage;
    private TextView errorMessage;

    private String server;
    private boolean loadFailed;
    private View fullScreen;
    private WebChromeClient.CustomViewCallback fullScreenDone;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        setContentView(R.layout.activity_main);
        root = findViewById(R.id.root);
        webHolder = findViewById(R.id.web_holder);
        loading = findViewById(R.id.loading);
        setup = findViewById(R.id.setup);
        error = findViewById(R.id.error);
        address = findViewById(R.id.address);
        setupMessage = findViewById(R.id.setup_message);
        errorMessage = findViewById(R.id.error_message);
        keepClearOfSystemBars();

        findViewById(R.id.connect).setOnClickListener(v -> connect());
        findViewById(R.id.retry).setOnClickListener(v -> open());
        findViewById(R.id.change_server).setOnClickListener(v -> showSetup());
        address.setOnEditorActionListener((v, action, event) -> {
            if (action != EditorInfo.IME_ACTION_GO) return false;
            connect();
            return true;
        });

        // An address saved on this phone wins over the one built into the APK
        server = ServerAddress.normalise(prefs().getString(KEY_SERVER, BuildConfig.SERVER_URL));
        if (server == null || ACTION_CHANGE_SERVER.equals(getIntent().getAction())) showSetup();
        else open();
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        if (ACTION_CHANGE_SERVER.equals(intent.getAction())) showSetup();
    }

    private SharedPreferences prefs() {
        return getSharedPreferences("pitwall", MODE_PRIVATE);
    }

    // ── Server address ──────────────────────────────────────────────────────

    private void showSetup() {
        address.setText(server == null ? "" : server);
        setupMessage.setVisibility(View.GONE);
        show(setup);
    }

    private void connect() {
        String typed = address.getText().toString().trim();
        // Left empty: back to the address built into the APK
        String url = ServerAddress.normalise(typed.isEmpty() ? BuildConfig.SERVER_URL : typed);
        if (url == null) {
            setupMessage.setText(R.string.bad_address);
            setupMessage.setVisibility(View.VISIBLE);
            return;
        }
        getSystemService(InputMethodManager.class).hideSoftInputFromWindow(address.getWindowToken(), 0);
        server = url;
        if (typed.isEmpty()) prefs().edit().remove(KEY_SERVER).apply();
        else prefs().edit().putString(KEY_SERVER, url).apply();
        open();
    }

    private void open() {
        dropWebView();      // a fresh one, so no page or history from another server is left
        web = newWebView();
        webHolder.addView(web, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        show(webHolder);
        loading.setVisibility(View.VISIBLE);
        web.loadUrl(server);
    }

    private void show(View view) {
        webHolder.setVisibility(view == webHolder ? View.VISIBLE : View.GONE);
        setup.setVisibility(view == setup ? View.VISIBLE : View.GONE);
        error.setVisibility(view == error ? View.VISIBLE : View.GONE);
        loading.setVisibility(View.GONE);
    }

    private void showError(String detail) {
        loadFailed = true;
        errorMessage.setText(getString(R.string.cannot_reach, server, detail));
        show(error);
    }

    // ── Web page ────────────────────────────────────────────────────────────

    @SuppressLint("SetJavaScriptEnabled")   // the dashboard is a JavaScript app, from the user's own server
    private WebView newWebView() {
        WebView view = new WebView(this);
        view.setBackgroundColor(getColor(R.color.background));
        WebSettings settings = view.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        WebView.setWebContentsDebuggingEnabled(
                (getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) != 0);
        view.setWebViewClient(new PageClient());
        view.setWebChromeClient(new FullScreenClient());
        view.setDownloadListener((url, agent, disposition, type, length) -> download(url, agent, disposition, type));
        return view;
    }

    private void dropWebView() {
        if (web == null) return;
        leaveFullScreen();
        webHolder.removeView(web);
        web.destroy();
        web = null;
    }

    private void download(String url, String agent, String disposition, String type) {
        if (!URLUtil.isNetworkUrl(url)) {
            Toast.makeText(this, R.string.download_failed, Toast.LENGTH_LONG).show();
            return;
        }
        String name = URLUtil.guessFileName(url, disposition, type);
        DownloadManager.Request request = new DownloadManager.Request(Uri.parse(url))
                .setTitle(name)
                .setMimeType(type)
                .addRequestHeader("User-Agent", agent)
                .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                .setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, name);
        String cookies = CookieManager.getInstance().getCookie(url);
        if (cookies != null) request.addRequestHeader("Cookie", cookies);
        getSystemService(DownloadManager.class).enqueue(request);
        Toast.makeText(this, getString(R.string.downloading, name), Toast.LENGTH_SHORT).show();
    }

    private class PageClient extends WebViewClient {
        @Override
        public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
            Uri url = request.getUrl();
            if (!request.isForMainFrame() || ServerAddress.opensInApp(server, url.toString())) return false;
            String scheme = url.getScheme();
            if ("https".equals(scheme) || "http".equals(scheme) || "mailto".equals(scheme)) {
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, url).addCategory(Intent.CATEGORY_BROWSABLE));
                } catch (ActivityNotFoundException e) {
                    Toast.makeText(MainActivity.this, R.string.no_browser, Toast.LENGTH_LONG).show();
                }
            }
            return true;
        }

        @Override
        public void onPageStarted(WebView view, String url, Bitmap icon) {
            loadFailed = false;
        }

        @Override
        public void onPageFinished(WebView view, String url) {
            if (view == web && !loadFailed) loading.setVisibility(View.GONE);
        }

        @Override
        public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError failure) {
            if (view == web && request.isForMainFrame()) showError(String.valueOf(failure.getDescription()));
        }

        @Override
        public void onReceivedHttpError(WebView view, WebResourceRequest request, WebResourceResponse response) {
            if (view == web && request.isForMainFrame()) showError("HTTP " + response.getStatusCode());
        }

        @Override
        public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
            // Android stopped the page to free memory; without this the whole app would close
            if (view == web) {
                dropWebView();
                showError(getString(R.string.page_stopped));
            }
            return true;
        }
    }

    // ── Full-screen video and charts ────────────────────────────────────────

    private class FullScreenClient extends WebChromeClient {
        @Override
        public void onShowCustomView(View view, CustomViewCallback done) {
            leaveFullScreen();
            fullScreen = view;
            fullScreenDone = done;
            view.setBackgroundColor(getColor(R.color.background));
            root.addView(view, new FrameLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
            showSystemBars(false);
        }

        @Override
        public void onHideCustomView() {
            leaveFullScreen();
        }
    }

    private void leaveFullScreen() {
        if (fullScreen == null) return;
        root.removeView(fullScreen);
        fullScreen = null;
        fullScreenDone.onCustomViewHidden();
        fullScreenDone = null;
        showSystemBars(true);
    }

    private void showSystemBars(boolean visible) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return;
        WindowInsetsController bars = getWindow().getInsetsController();
        if (bars == null) return;
        if (visible) {
            bars.show(WindowInsets.Type.systemBars());
        } else {
            bars.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
            bars.hide(WindowInsets.Type.systemBars());
        }
    }

    /** Android 15+ draws apps behind the status bar, notch and keyboard; pad the content away from them. */
    private void keepClearOfSystemBars() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return;
        getWindow().setDecorFitsSystemWindows(false);
        root.setOnApplyWindowInsetsListener((view, insets) -> {
            Insets i = insets.getInsets(WindowInsets.Type.systemBars()
                    | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
            view.setPadding(i.left, i.top, i.right, i.bottom);
            return WindowInsets.CONSUMED;
        });
    }

    // ── Back button and lifecycle ───────────────────────────────────────────

    @Override
    @SuppressWarnings("deprecation")    // the replacement needs AndroidX or Android 13; the manifest opts in to this one
    @SuppressLint("GestureBackNavigation")
    public void onBackPressed() {
        if (fullScreen != null) leaveFullScreen();
        else if (setup.getVisibility() == View.VISIBLE && web != null && !loadFailed) show(webHolder);
        else if (webHolder.getVisibility() == View.VISIBLE && web != null && web.canGoBack()) web.goBack();
        else moveTaskToBack(true);      // keep the loaded session instead of closing it
    }

    @Override
    protected void onDestroy() {
        dropWebView();
        super.onDestroy();
    }
}
