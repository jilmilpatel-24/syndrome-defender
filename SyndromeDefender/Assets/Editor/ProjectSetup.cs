// Editor helpers. Menu: Syndrome Defender > ...
// Also runnable from the command line:
//   Unity -batchmode -quit -projectPath SyndromeDefender -executeMethod SyndromeDefender.EditorTools.ProjectSetup.CreateMainScene
using SyndromeDefender.Game;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace SyndromeDefender.EditorTools
{
    [InitializeOnLoad]
    public static class ProjectSetup
    {
        const string ScenePath = "Assets/Scenes/Main.unity";

        static ProjectSetup()
        {
            // The backend runs on plain http://127.0.0.1, so allow non-HTTPS requests.
            if (PlayerSettings.insecureHttpOption != InsecureHttpOption.AlwaysAllowed)
                PlayerSettings.insecureHttpOption = InsecureHttpOption.AlwaysAllowed;
        }

        [MenuItem("Syndrome Defender/Create Main Scene")]
        public static void CreateMainScene()
        {
            var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);

            var camGo = new GameObject("Main Camera") { tag = "MainCamera" };
            var cam = camGo.AddComponent<Camera>();
            cam.orthographic = true;
            cam.clearFlags = CameraClearFlags.SolidColor;
            cam.backgroundColor = Palette.Background;
            camGo.transform.position = new Vector3(0, 0, -10);

            new GameObject("Syndrome Defender").AddComponent<GameManager>();

            System.IO.Directory.CreateDirectory("Assets/Scenes");
            EditorSceneManager.SaveScene(scene, ScenePath);
            EditorBuildSettings.scenes = new[] { new EditorBuildSettingsScene(ScenePath, true) };

            PlayerSettings.productName = "Syndrome Defender";
            PlayerSettings.companyName = "QFF26 Team";
            PlayerSettings.defaultScreenWidth = 1600;
            PlayerSettings.defaultScreenHeight = 900;
            PlayerSettings.fullScreenMode = FullScreenMode.Windowed;
            PlayerSettings.resizableWindow = true;
            PlayerSettings.runInBackground = true;  // keep talking to the backend when the window loses focus
            AssetDatabase.SaveAssets();
            Debug.Log("[SyndromeDefender] Main scene created at " + ScenePath);
        }

        [MenuItem("Syndrome Defender/Open Main Scene")]
        public static void OpenMainScene()
        {
            if (!System.IO.File.Exists(ScenePath)) CreateMainScene();
            else EditorSceneManager.OpenScene(ScenePath);
        }

        [MenuItem("Syndrome Defender/Build macOS App")]
        public static void BuildMac()
        {
            if (!System.IO.File.Exists(ScenePath)) CreateMainScene();
            PlayerSettings.runInBackground = true;
            var report = BuildPipeline.BuildPlayer(new BuildPlayerOptions
            {
                scenes = new[] { ScenePath },
                locationPathName = "Builds/macOS/SyndromeDefender.app",
                target = BuildTarget.StandaloneOSX,
                options = BuildOptions.None,
            });
            Debug.Log("[SyndromeDefender] Build result: " + report.summary.result +
                      " -> " + report.summary.outputPath);
            if (Application.isBatchMode && report.summary.result != UnityEditor.Build.Reporting.BuildResult.Succeeded)
                EditorApplication.Exit(1);
        }

        /// Browser version. Output goes straight into ../backend/webgl, which the backend serves at /play.
        [MenuItem("Syndrome Defender/Build WebGL (for the website)")]
        public static void BuildWebGL()
        {
            if (!System.IO.File.Exists(ScenePath)) CreateMainScene();
            PlayerSettings.runInBackground = true;
            // Gzip + decompression fallback: the page unzips the files itself,
            // so any web server can host them without special headers.
            PlayerSettings.WebGL.compressionFormat = WebGLCompressionFormat.Gzip;
            PlayerSettings.WebGL.decompressionFallback = true;
            PlayerSettings.WebGL.dataCaching = true;
            var report = BuildPipeline.BuildPlayer(new BuildPlayerOptions
            {
                scenes = new[] { ScenePath },
                locationPathName = "../backend/webgl",
                target = BuildTarget.WebGL,
                options = BuildOptions.None,
            });
            if (report.summary.result == UnityEditor.Build.Reporting.BuildResult.Succeeded)
                MakeWebPageFillWindow("../backend/webgl");
            Debug.Log("[SyndromeDefender] WebGL build result: " + report.summary.result +
                      " -> " + report.summary.outputPath + " (" + report.summary.totalSize / (1024 * 1024) + " MB)");
            if (Application.isBatchMode && report.summary.result != UnityEditor.Build.Reporting.BuildResult.Succeeded)
                EditorApplication.Exit(1);
        }

        /// Unity's default page uses a fixed 960x600 box on desktop. Use its "mobile" layout
        /// everywhere instead, so the game fills any browser window (laptops, projectors, phones).
        static void MakeWebPageFillWindow(string dir)
        {
            string index = System.IO.Path.Combine(dir, "index.html");
            string html = System.IO.File.ReadAllText(index);
            html = html.Replace("if (/iPhone|iPad|iPod|Android/i.test(navigator.userAgent)) {",
                                "if (true) { // Syndrome Defender: always fill the browser window");
            html = html.Replace("<title>Unity Web Player | Syndrome Defender</title>", "<title>Syndrome Defender</title>");
            System.IO.File.WriteAllText(index, html);

            string css = System.IO.Path.Combine(dir, "TemplateData", "style.css");
            System.IO.File.AppendAllText(css, "\nbody { background: #0E1320; overflow: hidden }\n#unity-canvas { background: #0E1320 }\n");
        }

        [MenuItem("Syndrome Defender/Open Backend Docs (localhost:8000)")]
        public static void OpenDocs() => Application.OpenURL("http://127.0.0.1:8000/docs");
    }
}
