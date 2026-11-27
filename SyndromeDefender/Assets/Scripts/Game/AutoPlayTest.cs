// Automatic smoke test: plays a few steps by itself and saves screenshots, then quits.
// Only active when the game is launched with:   -autoplaytest <output folder>
// Example (macOS build):
//   SyndromeDefender.app/Contents/MacOS/SyndromeDefender -autoplaytest /tmp/shots
using System;
using System.Collections;
using System.IO;
using System.Linq;
using UnityEngine;

namespace SyndromeDefender.Game
{
    public class AutoPlayTest : MonoBehaviour
    {
        string outDir;

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static void MaybeStart()
        {
            var args = Environment.GetCommandLineArgs();
            int i = Array.IndexOf(args, "-autoplaytest");
            if (i < 0 || i + 1 >= args.Length) return;
            var go = new GameObject("AutoPlayTest");
            DontDestroyOnLoad(go);
            go.AddComponent<AutoPlayTest>().outDir = args[i + 1];
        }

        IEnumerator Start()
        {
            Application.runInBackground = true;
            Directory.CreateDirectory(outDir);
            Debug.Log("[AutoPlayTest] started");
            GameManager gm = null;
            while (gm == null) { gm = FindAnyObjectByType<GameManager>(); yield return null; }

            yield return WaitUntil(() => gm.LevelsLoaded, 15);
            yield return Shot("1_menu");

            gm.DebugSetOpponent("smart");
            gm.DebugStartLevel(4);  // depolarizing: shows X, Z and both check colours
            yield return WaitUntil(() => gm.RoundActive, 20);
            yield return Shot("2_round");

            // mark the first qubits touching the first lit check, to show marks + live update
            var r = gm.CurrentRound;
            if (r.lit_checks.Length > 0)
            {
                var chk = r.layout.checks.First(c => c.id == r.lit_checks[0]);
                gm.DebugClick(chk.qubits[0]);
                if (chk.kind == "X") gm.DebugClick(chk.qubits[0]); // cycle X -> Z for X-checks
            }
            yield return Shot("3_marked");

            gm.DebugSubmit();
            yield return WaitUntil(() => !gm.Busy, 20);
            yield return new WaitForSeconds(0.3f);
            yield return Shot("4_result");

            gm.DebugStartLevel(5);  // distance 5
            yield return WaitUntil(() => gm.RoundActive, 20);
            yield return Shot("5_distance5");

            gm.DebugThreshold(false);
            yield return new WaitForSeconds(4f);
            yield return Shot("6_threshold");

            gm.DebugThreshold(true);
            yield return new WaitForSeconds(6f);
            yield return Shot("7_basic_vs_smart");

            Debug.Log("[AutoPlayTest] done -> " + outDir);
            Application.Quit();
        }

        static IEnumerator WaitUntil(Func<bool> cond, float timeout)
        {
            float t = 0;
            while (!cond() && t < timeout) { t += Time.unscaledDeltaTime; yield return null; }
            if (t >= timeout) Debug.LogWarning("[AutoPlayTest] timed out waiting");
        }

        IEnumerator Shot(string name)
        {
            yield return new WaitForSeconds(0.5f);
            yield return new WaitForEndOfFrame();
            string path = Path.Combine(outDir, name + ".png");
            ScreenCapture.CaptureScreenshot(path);
            Debug.Log("[AutoPlayTest] screenshot " + path);
            yield return new WaitForSeconds(0.3f);
        }
    }
}
