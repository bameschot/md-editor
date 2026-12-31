import com.android.build.api.variant.ApplicationAndroidComponentsExtension

plugins {
    id("com.android.application")
}

// md-editor.html is not copied into this project: every build takes the current file from
// md-editor/ and ships it as assets/md-editor.html.
abstract class CopyWebAssets : DefaultTask() {
    @get:InputFile abstract val html: RegularFileProperty
    @get:OutputDirectory abstract val outputDir: DirectoryProperty

    @TaskAction
    fun copy() {
        val dir = outputDir.get().asFile
        dir.deleteRecursively()
        dir.mkdirs()
        html.get().asFile.copyTo(File(dir, "md-editor.html"), overwrite = true)
    }
}

val copyWebAssets = tasks.register<CopyWebAssets>("copyWebAssets") {
    html.set(rootProject.layout.projectDirectory.file("../md-editor.html"))
    outputDir.set(layout.buildDirectory.dir("generated/webassets"))
}

// CI passes the build number (versionCode must grow for updates to install) and the signing key.
val buildNumber = (System.getenv("BUILD_NUMBER") ?: "1").toInt()
val keystorePath: String? = System.getenv("MDE_KEYSTORE")

android {
    namespace = "io.github.bameschot.mdeditor"
    compileSdk = 35

    defaultConfig {
        applicationId = "io.github.bameschot.mdeditor"
        minSdk = 24
        targetSdk = 35
        versionCode = buildNumber
        versionName = "1.0.$buildNumber"
    }

    signingConfigs {
        if (keystorePath != null) {
            create("release") {
                storeFile = file(keystorePath)
                storePassword = System.getenv("MDE_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("MDE_KEY_ALIAS")
                keyPassword = System.getenv("MDE_KEY_PASSWORD")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            // Without the key (a local build, or CI before the secrets are set) it is signed with the debug key.
            signingConfig = if (keystorePath != null) signingConfigs.getByName("release") else signingConfigs.getByName("debug")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

extensions.getByType(ApplicationAndroidComponentsExtension::class.java).onVariants { variant ->
    variant.sources.assets?.addGeneratedSourceDirectory(copyWebAssets, CopyWebAssets::outputDir)
}

dependencies {
    implementation("androidx.webkit:webkit:1.12.1")
}
