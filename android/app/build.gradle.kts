plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

// Each CI build gets a higher version code, so the phone accepts it as an update.
val buildNumber = (System.getenv("GITHUB_RUN_NUMBER") ?: "1").toInt()
val keystorePath: String? = System.getenv("SIGNING_KEYSTORE")

android {
    namespace = "app.ideacapture"
    compileSdk = 35

    defaultConfig {
        applicationId = "app.ideacapture"
        minSdk = 29
        targetSdk = 35
        versionCode = buildNumber
        versionName = "0.2.$buildNumber"
        ndk {
            abiFilters += listOf("arm64-v8a")  // the owner's phone; keeps the APK small
        }
    }

    signingConfigs {
        create("release") {
            if (keystorePath != null) {
                storeFile = file(keystorePath)
                storePassword = System.getenv("SIGNING_STORE_PASSWORD")
                keyAlias = System.getenv("SIGNING_KEY_ALIAS")
                keyPassword = System.getenv("SIGNING_KEY_PASSWORD")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            // Same key every build, so updates install over the previous version.
            signingConfig = if (keystorePath != null) signingConfigs.getByName("release") else signingConfigs.getByName("debug")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
    buildFeatures {
        buildConfig = true
    }
    lint {
        abortOnError = true
        checkReleaseBuilds = true
    }
    testOptions {
        unitTests.all {
            it.systemProperty("vaultSamples", System.getenv("VAULT_SAMPLES") ?: "")
        }
    }
}

// The check-in's Python lives once, at the repo root. It is copied into the build here; never
// keep a second copy under android/.
val repoRoot = rootProject.projectDir.parentFile
val pythonModules = listOf(
    "vault.py", "checkins.py", "cards.py", "advisor.py", "claude_http.py", "checkin_flow.py",
    "checkin_labels.py", "echoes.py", "app_files.py", "phone_bridge.py",
)
val pythonSrc = layout.buildDirectory.dir("python-src")
val selftestAssets = layout.buildDirectory.dir("selftest-assets")

val copyPython by tasks.registering(Copy::class) {
    from(repoRoot) { include(pythonModules) }
    into(pythonSrc)
    doLast {
        val missing = pythonModules.filterNot { pythonSrc.get().file(it).asFile.exists() }
        check(missing.isEmpty()) { "Python modules missing from the build: $missing" }
    }
}

val copySampleVault by tasks.registering(Copy::class) {
    from(File(repoRoot, "tests/samples/vault"))
    into(selftestAssets.map { it.dir("samplevault") })
}

android.sourceSets.getByName("main").assets.srcDir(selftestAssets)
tasks.named("preBuild") { dependsOn(copyPython, copySampleVault) }
// Chaquopy's and Android's merge steps read the copied files: declare it, so Gradle orders them.
tasks.matching { it.name.endsWith("PythonSources") }.configureEach { dependsOn(copyPython) }
tasks.matching { it.name.endsWith("Assets") && it.name != "copySampleVault" }.configureEach {
    dependsOn(copySampleVault)
}

chaquopy {
    defaultConfig {
        version = "3.12"
        pip {
            install("pyyaml==6.0.3")
            install("numpy==1.26.2")
        }
    }
    sourceSets {
        getByName("main") {
            srcDir(pythonSrc)
        }
    }
}

dependencies {
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")  // Android's org.json is only a stub in JVM tests
}
