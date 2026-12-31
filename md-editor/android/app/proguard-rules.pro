# Methods the page calls through window.MDAndroid.
-keepclassmembers class io.github.bameschot.mdeditor.MainActivity$Bridge {
    @android.webkit.JavascriptInterface <methods>;
}
