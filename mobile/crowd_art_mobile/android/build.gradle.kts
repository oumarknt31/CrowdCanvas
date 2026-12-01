allprojects {
    repositories {
        google()
        mavenCentral()
    }
}

val newBuildDir: Directory =
    rootProject.layout.buildDirectory
        .dir("../../build")
        .get()
rootProject.layout.buildDirectory.value(newBuildDir)

subprojects {
    val newSubprojectBuildDir: Directory = newBuildDir.dir(project.name)
    project.layout.buildDirectory.value(newSubprojectBuildDir)
}
subprojects {
    project.evaluationDependsOn(":app")
}

tasks.register<Delete>("clean") {
    delete(rootProject.layout.buildDirectory)
}

// Some plugins (tflite_flutter 0.12.1) set Java 11 but leave Kotlin at the toolchain default (21);
// Gradle refuses the mismatch. Make each module's Kotlin target follow its own Java target.
subprojects {
    tasks.withType<org.jetbrains.kotlin.gradle.tasks.KotlinCompile>().configureEach {
        val javaTarget = project.provider {
            project.tasks.withType<JavaCompile>().firstOrNull()?.targetCompatibility ?: "17"
        }
        compilerOptions.jvmTarget.set(javaTarget.map { org.jetbrains.kotlin.gradle.dsl.JvmTarget.fromTarget(it) })
    }
}
