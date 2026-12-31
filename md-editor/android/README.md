# MD Editor for Android

An Android app (APK) that ships `../md-editor.html` and runs it fully offline in a WebView.

- The page is served from WebViewAssetLoader's private address (`https://appassets.androidplatform.net/assets/md-editor.html`), so `localStorage`, IndexedDB and the clipboard work as on the web.
- Documents live in the app's own storage, separate from the browser version. Move documents between them with Export / Import (JSON backup).
- Nothing is fetched from the internet. The one exception is remote pictures that a document has been allowed to load.
- The page reaches the app through `window.MDAndroid`:
  - Saving files (Download .md, exports, PNGs) opens the system "save as" picker.
  - Print / save as PDF opens the system print dialog.
  - The theme sets the system bar colours.
- Import and picture uploads use the system file picker.
- Presentation mode goes full screen.
- Links to other sites open in the browser.
- The back button closes the topmost dialog, menu, presentation or mode (`window.mdBack()`). With nothing open, it puts the app in the background.
- Folder workspaces (the File System Access API) are not available in a WebView, so that option does not show.

## Building

GitHub Actions (`.github/workflows/md-editor-android.yml`) builds the APK whenever `md-editor/` changes:

- **Any branch:** the APK is kept as the workflow run's `md-editor-apk` artifact.
- **`main`:** if the signing secrets are set, the APK is also published as a GitHub Release `md-editor-v1.0.<run>`. Open that page on your phone to download and install it.

The version code is the run number, so every build installs over the previous one.

To build locally (Android SDK and JDK 17 needed), run `gradle -p md-editor/android assembleRelease`. The result is in `app/build/outputs/apk/release/`.

## Signing key (one-time setup)

Android only installs an update over an existing app when both are signed with the same key. Make one key and keep it forever. Losing it means uninstalling the app, and with it its documents, before a newer build can be installed.

1. On your computer:

   ```sh
   keytool -genkeypair -keystore mde-release.jks -storetype PKCS12 -alias mdeditor \
     -keyalg RSA -keysize 4096 -validity 10000 -dname "CN=MD Editor"
   base64 -w0 mde-release.jks > mde-release.jks.b64   # macOS: base64 -i mde-release.jks -o mde-release.jks.b64
   ```

   Use one password for both the keystore and the key.
2. In GitHub, go to the repository's **Settings → Secrets and variables → Actions → New repository secret** and add:
   - `MDE_KEYSTORE_BASE64`: the contents of `mde-release.jks.b64`
   - `MDE_KEYSTORE_PASSWORD`: the password
   - `MDE_KEY_PASSWORD`: the password
   - `MDE_KEY_ALIAS`: `mdeditor`
3. Keep `mde-release.jks` and its password somewhere safe, such as a password manager. Never commit it: `*.jks` is ignored here.

Until the secrets exist, builds are signed with the runner's throwaway debug key and no release is published.
