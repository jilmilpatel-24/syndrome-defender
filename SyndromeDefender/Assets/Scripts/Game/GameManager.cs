// Runs the whole game: menu -> level -> rounds -> results, plus the Threshold Lab.
//
// Round loop:
//   1. Ask the backend for a round (it runs a Qiskit syndrome circuit) -> lit checks.
//   2. Player clicks qubits to mark corrections. Checks update live:
//        shown = observed syndrome XOR (syndrome of the player's correction)
//      so a check goes dark once the player's marks explain it.
//   3. Submit -> backend judges the player AND the MWPM decoder on the same round.
//   4. Reveal the real errors + decoder's choice, explain the outcome, score it.
using System.Collections.Generic;
using System.Linq;
using SyndromeDefender.Api;
using SyndromeDefender.UI;
using UnityEngine;
using UnityEngine.UI;

namespace SyndromeDefender.Game
{
    public class GameManager : MonoBehaviour
    {
        public const int RoundsPerLevel = 5;

        BackendClient api;
        BoardView board;
        Camera cam;

        // --- UI -----------------------------------------------------------
        RectTransform canvasRoot, menu, hud, side, threshold, levelList, chartArea;
        Text menuStatus, levelTitle, roundText, scoreText, lessonText, liveText;
        Text sideTitle, sideBody, sideStats, chartInfo, labSubtitle;
        Button submitBtn, clearBtn, nextBtn, retryBtn, rivalBtn;

        // --- state --------------------------------------------------------
        LevelInfo[] levels = new LevelInfo[0];
        LevelInfo level;
        int roundNo, score, playerSaves, decoderSaves, beatDecoder;
        int yCaughtTotal, ySeenTotal;

        // Which decoder the player competes against: "basic" MWPM or "smart" (Y-aware) MWPM
        static string opponent = "basic";
        static string RivalName => opponent == "smart" ? "Smart decoder" : "Basic decoder";
        RoundResponse round;
        bool[] observed;
        readonly Dictionary<int, string> marks = new();
        bool roundActive, busy, levelFinished;
        int lastScreenW, lastScreenH;

        // --- hooks used by AutoPlayTest (and handy for debugging) ----------
        public bool LevelsLoaded => levels.Length > 0;
        public bool Busy => busy;
        public bool RoundActive => roundActive;
        public RoundResponse CurrentRound => round;
        public void DebugStartLevel(int id) { foreach (var l in levels) if (l.id == id) StartLevel(l); }
        public void DebugClick(int qubit) => OnQubitClicked(qubit);
        public void DebugSubmit() => Submit();
        public void DebugNext() => OnNext();
        public void DebugThreshold(bool mixed = false) => ShowThreshold(mixed);
        public void DebugSetOpponent(string o) { opponent = o; RefreshRivalButton(); }

        // ===================================================================
        void Start()
        {
            SetupCamera();
            api = gameObject.AddComponent<BackendClient>();
            board = new GameObject("Board").AddComponent<BoardView>();
            board.QubitClicked += OnQubitClicked;
            board.QubitRightClicked += OnQubitRightClicked;
            BuildUI();
            ShowMenu();  // also connects to the backend
        }

        void SetupCamera()
        {
            cam = Camera.main;
            if (cam == null)
            {
                var go = new GameObject("Main Camera") { tag = "MainCamera" };
                cam = go.AddComponent<Camera>();
            }
            cam.orthographic = true;
            cam.clearFlags = CameraClearFlags.SolidColor;
            cam.backgroundColor = Palette.Background;
            cam.transform.position = new Vector3(0, 0, -10);
            cam.transform.rotation = Quaternion.identity;
        }

        void Update()
        {
            if (Screen.width != lastScreenW || Screen.height != lastScreenH) FitCamera();

            if (roundActive && !busy)
            {
                if (Input.GetKeyDown(KeyCode.Return) || Input.GetKeyDown(KeyCode.Space)) Submit();
                if (Input.GetKeyDown(KeyCode.Backspace) || Input.GetKeyDown(KeyCode.C)) ClearMarks();
            }
            else if (!roundActive && side.gameObject.activeSelf && nextBtn.gameObject.activeSelf && !busy)
            {
                if (Input.GetKeyDown(KeyCode.Return) || Input.GetKeyDown(KeyCode.Space)) OnNext();
            }
            if (Input.GetKeyDown(KeyCode.Escape)) ShowMenu();
        }

        // ===================================================================
        // Menu
        // ===================================================================
        void LoadLevels()
        {
            menuStatus.text = "Connecting to the quantum backend…";
            menuStatus.color = Palette.TextDim;
            retryBtn.gameObject.SetActive(false);
            StartCoroutine(api.Get<LevelsResponse>("/levels", r =>
            {
                levels = r.levels ?? new LevelInfo[0];
                menuStatus.text = $"Backend connected  ({api.baseUrl})";
                menuStatus.color = Palette.Good;
                PopulateLevels();
            }, err =>
            {
                menuStatus.text =
                    "Can't reach the backend. Start it in a terminal:\n" +
                    "<color=#FFC857>cd backend && source .venv/bin/activate && " +
                    "uvicorn syndrome_defender.server:app --reload --port 8000</color>\n" +
                    $"<size=18>({err})</size>";
                menuStatus.color = Palette.Bad;
                retryBtn.gameObject.SetActive(true);
            }));
        }

        void PopulateLevels()
        {
            foreach (Transform c in levelList) Destroy(c.gameObject);
            foreach (var lv in levels)
            {
                var l = lv;
                string noise = l.mode switch
                {
                    "bitflip" => "bit-flips (X)",
                    "phaseflip" => "phase-flips (Z)",
                    _ => "X, Y and Z errors",
                };
                string extra = l.measurement_error > 0 ? $" · faulty sensors {l.measurement_error:P0}" : "";
                var b = UIFactory.Button(levelList,
                    $"{l.id}. {l.name}   <size=20><color=#9AA4B8>distance {l.distance} · {noise} · p = {l.p:P0}{extra}</color></size>",
                    () => StartLevel(l), Palette.Button, 28, 64);
                b.GetComponentInChildren<Text>().alignment = TextAnchor.MiddleLeft;
            }
        }

        void ShowMenu()
        {
            StopAllCoroutines();
            busy = false;
            roundActive = false;
            board.Clear();
            menu.gameObject.SetActive(true);
            hud.gameObject.SetActive(false);
            side.gameObject.SetActive(false);
            threshold.gameObject.SetActive(false);
            if (levels.Length == 0 && menuStatus != null) LoadLevels();
        }

        // ===================================================================
        // Level & rounds
        // ===================================================================
        void StartLevel(LevelInfo lv)
        {
            level = lv;
            roundNo = 0;
            score = playerSaves = decoderSaves = beatDecoder = 0;
            yCaughtTotal = ySeenTotal = 0;
            levelFinished = false;
            menu.gameObject.SetActive(false);
            threshold.gameObject.SetActive(false);
            hud.gameObject.SetActive(true);
            side.gameObject.SetActive(true);
            levelTitle.text = $"Level {lv.id}: {lv.name}";
            lessonText.text = lv.lesson;
            NextRound();
        }

        void NextRound()
        {
            if (roundNo >= RoundsPerLevel) { FinishLevel(); return; }
            roundNo++;
            busy = true;
            roundActive = false;
            UpdateHud();
            SetSide("Measuring…", "Running the syndrome-extraction circuit on the Qiskit Aer simulator.", "");
            nextBtn.gameObject.SetActive(false);

            StartCoroutine(api.Post<RoundResponse>("/round", $"{{\"level\":{level.id}}}", OnRound, err =>
            {
                busy = false;
                SetSide("Backend error", err, "");
                nextBtn.gameObject.SetActive(true);
                UIFactory.SetButtonText(nextBtn, "Back to menu");
                levelFinished = true;
            }));
        }

        void OnRound(RoundResponse r)
        {
            round = r;
            busy = false;
            marks.Clear();
            observed = new bool[r.layout.checks.Length];
            foreach (int id in r.lit_checks) observed[id] = true;

            board.Build(r.layout);
            board.InputEnabled = true;
            FitCamera();
            RefreshChecks();

            roundActive = true;
            submitBtn.interactable = true;
            clearBtn.interactable = true;
            UpdateHud();
            SetSide("Your move", HowToPlay(), Legend());
        }

        string HowToPlay()
        {
            string click = level.mode switch
            {
                "bitflip" => "<b>Click</b> a qubit to mark an <color=#FF6B6B>X</color> correction (click again to remove).",
                "phaseflip" => "<b>Click</b> a qubit to mark a <color=#B57BFF>Z</color> correction (click again to remove).",
                _ => "<b>Click</b> a qubit to cycle <color=#FF6B6B>X</color> → <color=#B57BFF>Z</color> → <color=#4ADE80>Y</color> → none.",
            };
            string yHint = level.mode == "depolarizing"
                ? "\n\n<color=#4ADE80>Y Hunter:</color> a qubit that explains an amber AND a blue alarm is probably a <b>Y</b> error. " +
                  "Mark it as Y for <b>+25</b>. The basic decoder can't connect the two colours."
                : "";
            string sensors = level.measurement_error > 0
                ? "\n\n<color=#FFC857>Careful: some sensors lie. A lit check may be a false alarm.</color>"
                : "";
            return "Noise hit some hidden qubits. The glowing checks tell you <i>where error chains end</i>.\n\n" +
                   click + " <b>Right-click</b> clears a qubit.\n\n" +
                   "Checks go dark once your marks explain them. Press <b>Submit</b> (or Space) when you think you've found it." +
                   yHint + sensors;
        }

        static string Legend() =>
            "<color=#FFB23F>■ Z-check</color>: lights up for X (bit-flip) errors\n" +
            "<color=#4F9DFF>■ X-check</color>: lights up for Z (phase-flip) errors\n" +
            "A Y error is both, so it lights up both kinds.";

        void OnQubitClicked(int q)
        {
            if (!roundActive || busy) return;
            marks.TryGetValue(q, out var m);
            m ??= "";
            string next = level.mode switch
            {
                "bitflip" => m == "" ? "X" : "",
                "phaseflip" => m == "" ? "Z" : "",
                _ => m switch { "" => "X", "X" => "Z", "Z" => "Y", _ => "" },
            };
            SetMark(q, next);
        }

        void OnQubitRightClicked(int q)
        {
            if (!roundActive || busy) return;
            SetMark(q, "");
        }

        void SetMark(int q, string m)
        {
            if (string.IsNullOrEmpty(m)) marks.Remove(q); else marks[q] = m;
            board.SetMark(q, m);
            RefreshChecks();
        }

        void ClearMarks()
        {
            foreach (var q in marks.Keys.ToList()) board.SetMark(q, "");
            marks.Clear();
            RefreshChecks();
        }

        /// shown = observed XOR parity of the player's marks on that check
        void RefreshChecks()
        {
            if (round == null) return;
            int lit = 0;
            foreach (var c in round.layout.checks)
            {
                bool flip = false;
                foreach (int q in c.qubits)
                {
                    if (!marks.TryGetValue(q, out var m)) continue;
                    bool hasX = m == "X" || m == "Y";
                    bool hasZ = m == "Z" || m == "Y";
                    // Z-checks see X components, X-checks see Z components
                    if ((c.kind == "Z" && hasX) || (c.kind == "X" && hasZ)) flip = !flip;
                }
                bool on = observed[c.id] ^ flip;
                if (on) lit++;
                board.SetCheckLit(c.id, on);
            }
            liveText.text = lit == 0
                ? "<color=#4ADE80>All checks dark.</color> Submit when ready."
                : $"<color=#FFC857>{lit}</color> check{(lit == 1 ? "" : "s")} still lit · {marks.Count} correction{(marks.Count == 1 ? "" : "s")} marked";
        }

        void Submit()
        {
            if (!roundActive || busy) return;
            busy = true;
            roundActive = false;
            board.InputEnabled = false;
            submitBtn.interactable = false;
            clearBtn.interactable = false;

            var req = new SubmitRequest
            {
                x_flips = marks.Where(kv => kv.Value == "X" || kv.Value == "Y").Select(kv => kv.Key).ToArray(),
                z_flips = marks.Where(kv => kv.Value == "Z" || kv.Value == "Y").Select(kv => kv.Key).ToArray(),
                opponent = opponent,
            };
            StartCoroutine(api.Post<SubmitResponse>($"/round/{round.round_id}/submit", JsonUtility.ToJson(req), OnResult, err =>
            {
                busy = false;
                roundActive = true;
                board.InputEnabled = true;
                submitBtn.interactable = clearBtn.interactable = true;
                SetSide("Couldn't submit", err, "");
            }));
        }

        void OnResult(SubmitResponse res)
        {
            busy = false;
            board.Reveal(res.true_error.labels, res.decoder.x_flips, res.decoder.z_flips);

            // show the TRUE syndrome after reveal (useful when sensors lied)
            var trueLit = new HashSet<int>(res.true_syndrome ?? new int[0]);
            foreach (var c in round.layout.checks) board.SetCheckLit(c.id, trueLit.Contains(c.id));

            int gained = 0;
            if (res.player.success) { playerSaves++; gained += 100; }
            if (res.decoder.success) decoderSaves++;
            if (res.verdict == "player_beat_decoder") { beatDecoder++; gained += 50; }
            int yBonus = 25 * res.y_caught;
            gained += yBonus;
            yCaughtTotal += res.y_caught;
            ySeenTotal += res.y_total;
            score += gained;

            string title = res.verdict switch
            {
                "player_beat_decoder" => $"<color=#4ADE80>You beat the {RivalName.ToLower()}!</color>",
                "both_saved" => "<color=#4ADE80>Qubit saved!</color>",
                "decoder_won" => $"<color=#FF5C7A>The {RivalName.ToLower()} won this one</color>",
                _ => "<color=#FF5C7A>Logical qubit lost</color>",
            };

            string body = "<b>You:</b> " + Explain(res.player) + $"\n\n<b>{RivalName}:</b> " + Explain(res.decoder);

            if (res.y_total > 0)
            {
                string errs = res.y_total == 1 ? "1 Y error" : $"{res.y_total} Y errors";
                if (res.y_caught == res.y_total)
                    body += $"\n\n<color=#4ADE80>Y Hunter!</color> You spotted {errs} (bit-flip AND phase-flip on one qubit): <b>+{yBonus}</b>.";
                else if (res.y_caught > 0)
                    body += $"\n\n<color=#4ADE80>Y Hunter:</color> you caught {res.y_caught} of {errs}: <b>+{yBonus}</b>.";
                else
                    body += $"\n\n<color=#4ADE80>Missed Y:</color> this round had {errs}. A qubit lighting amber and blue together is a Y. " +
                            "Click it 3 times to mark Y (+25 each).";
                body += $" The {RivalName.ToLower()} fixed {res.y_caught_by_decoder} of them as Y.";
            }

            bool decoderDiffers = res.decoder.success &&
                                  (!SameSet(res.decoder.x_flips, res.true_error.x) || !SameSet(res.decoder.z_flips, res.true_error.z));
            if (decoderDiffers)
                body += "\n\n<color=#22D3EE>Notice:</color> the decoder's fix isn't the same as the real error, but it still works. " +
                        "The difference is a stabilizer (a check pattern), and that doesn't change the stored data.";

            if (level.measurement_error > 0 && !SameSet(round.lit_checks, res.true_syndrome))
                body += "\n\n<color=#FFC857>Some sensors lied this round:</color> the lit checks you saw weren't the true syndrome.";

            string stats =
                $"<color=#FF3B5C>○ red ring</color> = where the real error was\n" +
                $"<color=#22D3EE>● cyan badge</color> = decoder's correction\n\n" +
                $"+{gained} points   ·   You {playerSaves}  vs  {RivalName} {decoderSaves}";

            SetSide(title, body, stats);
            UpdateHud();
            nextBtn.gameObject.SetActive(true);
            UIFactory.SetButtonText(nextBtn, roundNo >= RoundsPerLevel ? "Finish level ►" : "Next round ►");
        }

        static string Explain(JudgeResult j) => j.outcome switch
        {
            "saved" => $"<color=#4ADE80>saved</color> with {j.num_flips} correction{(j.num_flips == 1 ? "" : "s")}.",
            "checks_still_lit" =>
                $"<color=#FF5C7A>checks still lit</color>: the correction doesn't explain the syndrome, so errors remain.",
            "logical_error" =>
                "<color=#FF5C7A>logical error!</color> Every check went dark, but error + correction formed a chain across " +
                "the whole board. The data flipped silently.",
            _ => j.outcome,
        };

        static bool SameSet(int[] a, int[] b)
        {
            var sa = new HashSet<int>(a ?? new int[0]);
            return sa.SetEquals(b ?? new int[0]);
        }

        void OnNext()
        {
            if (levelFinished) { ShowMenu(); return; }
            if (roundNo >= RoundsPerLevel) FinishLevel();
            else NextRound();
        }

        void FinishLevel()
        {
            levelFinished = true;
            roundActive = false;
            board.InputEnabled = false;
            string verdict = playerSaves > decoderSaves ? $"<color=#4ADE80>You out-decoded the {RivalName.ToLower()}!</color>"
                : playerSaves == decoderSaves ? $"<color=#FFC857>A tie with the {RivalName.ToLower()}.</color>"
                : $"<color=#FF5C7A>The {RivalName.ToLower()} wins this level.</color>";
            SetSide($"Level {level.id} complete", verdict + "\n\n" + level.lesson,
                $"Score {score}\nYou saved {playerSaves}/{RoundsPerLevel} · {RivalName} saved {decoderSaves}/{RoundsPerLevel}\n" +
                $"Rounds where you beat it: {beatDecoder}" +
                (ySeenTotal > 0 ? $"\nY errors caught: {yCaughtTotal}/{ySeenTotal}" : ""));
            nextBtn.gameObject.SetActive(true);
            UIFactory.SetButtonText(nextBtn, "Back to levels");
        }

        void UpdateHud()
        {
            if (level == null) return;
            roundText.text = $"Round {Mathf.Min(roundNo, RoundsPerLevel)} / {RoundsPerLevel}";
            scoreText.text = $"Score {score}\n<size=22><color=#9AA4B8>You {playerSaves} · {RivalName} {decoderSaves}</color></size>";
        }

        void SetSide(string title, string body, string stats)
        {
            sideTitle.text = title;
            sideBody.text = body;
            sideStats.text = stats;
        }

        // ===================================================================
        // Camera: keep the board inside the left part of the screen
        // ===================================================================
        void FitCamera()
        {
            lastScreenW = Screen.width;
            lastScreenH = Screen.height;
            if (cam == null || board == null || board.Distance == 0) return;

            const float usableW = 0.6f, centreX = 0.31f;  // left 60% of the screen
            const float bottom = 0.13f, top = 0.83f;      // between bottom bar and HUD
            float d = board.Distance + 0.8f;
            float aspect = (float)Screen.width / Mathf.Max(1, Screen.height);
            float size = Mathf.Max(d / (2f * (top - bottom)), d / (2f * aspect * usableW));
            cam.orthographicSize = size;

            Vector3 c = board.BoardBounds().center;
            float camX = c.x + (0.5f - centreX) * 2f * size * aspect;
            float camY = c.y + (0.5f - (bottom + top) / 2f) * 2f * size;
            cam.transform.position = new Vector3(camX, camY, -10);
        }

        // ===================================================================
        // Threshold Lab
        // ===================================================================
        bool mixedLab;

        void ShowThreshold() => ShowThreshold(mixedLab);

        /// mixed = false: bit-flip noise, d = 3/5/7, basic decoder -> shows the threshold.
        /// mixed = true: X/Y/Z noise, basic vs smart decoder -> shows what the Y clue is worth.
        /// Must match LAB_PRESETS in backend/server.py so results come from the cache instantly.
        void ShowThreshold(bool mixed)
        {
            mixedLab = mixed;
            menu.gameObject.SetActive(false);
            threshold.gameObject.SetActive(true);
            foreach (Transform c in chartArea) Destroy(c.gameObject);
            chartInfo.text = "Simulating thousands of rounds for each code size…";
            labSubtitle.text = mixed
                ? "Mixed X/Y/Z noise: does linking amber and blue alarms beat the basic decoder?"
                : "Does a bigger surface code always protect better? Let's measure it.";

            var req = new ThresholdRequest
            {
                distances = new[] { 3, 5, 7 },
                physical_error_rates = new[] { 0.02f, 0.04f, 0.06f, 0.08f, 0.10f, 0.12f, 0.14f, 0.16f },
                mode = mixed ? "depolarizing" : "bitflip",
                shots = mixed ? 3000 : 20000,
                decoders = mixed ? new[] { "basic", "smart" } : new[] { "basic" },
            };
            StartCoroutine(api.Post<ThresholdResponse>("/threshold", JsonUtility.ToJson(req), DrawChart,
                err => chartInfo.text = "<color=#FF5C7A>Backend error:</color> " + err));
        }

        void DrawChart(ThresholdResponse r)
        {
            foreach (Transform c in chartArea) Destroy(c.gameObject);
            Vector2 size = chartArea.rect.size;
            float w = size.x, h = size.y;
            float pMax = 0.17f, rMax = 0.35f;
            Vector2 P(float p, float rate) => new Vector2(p / pMax * w, Mathf.Min(rate, rMax) / rMax * h);

            // axes + grid
            UIFactory.Line(chartArea, Vector2.zero, new Vector2(w, 0), 3, Palette.TextDim);
            UIFactory.Line(chartArea, Vector2.zero, new Vector2(0, h), 3, Palette.TextDim);
            for (float p = 0.04f; p < pMax; p += 0.04f)
            {
                UIFactory.Line(chartArea, P(p, 0), P(p, rMax), 1, new Color(1, 1, 1, 0.06f));
                UIFactory.PlacedLabel(chartArea, P(p, 0) + new Vector2(0, -26), $"{p:P0}", 20, Palette.TextDim);
            }
            for (float y = 0.1f; y <= rMax + 1e-4f; y += 0.1f)
            {
                UIFactory.Line(chartArea, P(0, y), P(pMax, y), 1, new Color(1, 1, 1, 0.06f));
                UIFactory.PlacedLabel(chartArea, P(0, y) + new Vector2(-12, 0), $"{y:P0}", 20, Palette.TextDim, TextAnchor.MiddleRight, 90);
            }
            UIFactory.PlacedLabel(chartArea, new Vector2(w / 2, -62), "physical error rate p (chance each qubit flips)", 22, Palette.Text, TextAnchor.MiddleCenter, 700);
            var yl = UIFactory.PlacedLabel(chartArea, new Vector2(-92, h / 2), "logical error rate (data lost)", 22, Palette.Text, TextAnchor.MiddleCenter, 500);
            yl.rectTransform.localRotation = Quaternion.Euler(0, 0, 90);

            // "no protection" reference line: an unprotected qubit fails with probability p
            UIFactory.Line(chartArea, P(0, 0), P(pMax, pMax), 2, new Color(1, 1, 1, 0.25f));
            UIFactory.PlacedLabel(chartArea, P(0.155f, 0.168f), "no code", 18, Palette.TextDim);

            bool mixed = r.mode == "depolarizing";
            Color ColorFor(int d) => d <= 3 ? Palette.ZCheckOn : d == 5 ? Palette.XCheckOn : Palette.Good;
            foreach (var curve in r.curves)
            {
                bool smart = curve.decoder == "smart";
                var col = ColorFor(curve.distance);
                if (mixed && !smart) col.a = 0.5f;  // basic decoder = faint line
                float width = mixed && !smart ? 3 : 5;
                for (int k = 0; k + 1 < r.physical_error_rate.Length; k++)
                    UIFactory.Line(chartArea, P(r.physical_error_rate[k], curve.logical_error_rate[k]),
                        P(r.physical_error_rate[k + 1], curve.logical_error_rate[k + 1]), width, col);
                if (mixed) continue;  // mixed chart: colour key in the info panel instead (curves meet at the right edge)
                int last = r.physical_error_rate.Length - 1;
                UIFactory.PlacedLabel(chartArea, P(r.physical_error_rate[last], curve.logical_error_rate[last]) + new Vector2(14, 0),
                    $"d = {curve.distance}", 24, col, TextAnchor.MiddleLeft, 120);
            }

            if (mixed) { DescribeDecoderComparison(r); return; }

            // estimate where smallest and largest code cross
            string crossing = "";
            if (r.curves.Length >= 2)
            {
                var a = r.curves[0].logical_error_rate;
                var b = r.curves[r.curves.Length - 1].logical_error_rate;
                for (int k = 0; k + 1 < a.Length; k++)
                {
                    float d0 = b[k] - a[k], d1 = b[k + 1] - a[k + 1];
                    if (d0 < 0 && d1 >= 0)
                    {
                        float t = d0 / (d0 - d1);
                        float pc = Mathf.Lerp(r.physical_error_rate[k], r.physical_error_rate[k + 1], t);
                        UIFactory.Line(chartArea, P(pc, 0), P(pc, rMax), 2, Palette.Warn);
                        UIFactory.PlacedLabel(chartArea, P(pc, rMax) + new Vector2(0, 18), $"threshold ≈ {pc:P1}", 24, Palette.Warn);
                        crossing = $"The curves cross near <color=#FFC857>p ≈ {pc:P1}</color>: the <b>threshold</b>.";
                        break;
                    }
                }
            }

            chartInfo.text =
                $"{crossing}\n\n" +
                "<b>Left of the threshold</b>, bigger codes (d = 7) lose data far less often than small ones: adding qubits helps.\n\n" +
                "<b>Right of it</b>, bigger codes are <i>worse</i>: more qubits means more places for errors to pile up.\n\n" +
                "That's why real quantum computers must push hardware error rates below threshold <i>before</i> scaling up.\n\n" +
                $"<size=20><color=#9AA4B8>{r.shots} simulated rounds per point · bit-flip noise · MWPM decoder (PyMatching)</color></size>";
        }

        void DescribeDecoderComparison(ThresholdResponse r)
        {
            int dMax = r.curves.Max(c => c.distance);
            var basic = r.curves.First(c => c.distance == dMax && c.decoder != "smart").logical_error_rate;
            var smart = r.curves.First(c => c.distance == dMax && c.decoder == "smart").logical_error_rate;
            int k = 0;
            for (int i = 0; i < r.physical_error_rate.Length; i++)
                if (Mathf.Abs(r.physical_error_rate[i] - 0.10f) < Mathf.Abs(r.physical_error_rate[k] - 0.10f)) k = i;
            float b = basic[k], s = smart[k];
            float gain = b > 0 ? 1f - s / b : 0f;
            chartInfo.text =
                "<color=#FFB23F>■ d = 3</color>   <color=#4F9DFF>■ d = 5</color>   <color=#4ADE80>■ d = 7</color>\n" +
                "<b>Thick lines</b> = smart (Y-aware) decoder.\n<b>Faint lines</b> = basic decoder, on the same random errors.\n\n" +
                $"At p = {r.physical_error_rate[k]:P0} on the {dMax}×{dMax} code the basic decoder loses the data in " +
                $"<color=#FF5C7A>{b:P1}</color> of rounds, the smart one in <color=#4ADE80>{s:P1}</color>: " +
                $"<b>{gain:P0} fewer failures</b>.\n\n" +
                "The smart decoder links amber and blue alarms: when one qubit explains both, it's probably a Y error. " +
                "The bigger the board, the more ambiguous patterns that clue resolves.\n\n" +
                "This is the weakness you can exploit in <b>Full Storm</b> against the basic decoder.\n\n" +
                $"<size=20><color=#9AA4B8>{r.shots} simulated rounds per point · X/Y/Z noise · PyMatching</color></size>";
        }

        void ToggleRival()
        {
            opponent = opponent == "smart" ? "basic" : "smart";
            RefreshRivalButton();
        }

        void RefreshRivalButton()
        {
            if (rivalBtn == null) return;
            UIFactory.SetButtonText(rivalBtn, opponent == "smart"
                ? "Rival: Smart decoder (Y-aware)"
                : "Rival: Basic decoder");
        }

        // ===================================================================
        // UI construction
        // ===================================================================
        void BuildUI()
        {
            var canvas = UIFactory.CreateCanvas();
            canvasRoot = (RectTransform)canvas.transform;

            // ---------- Menu ----------
            menu = UIFactory.Panel(canvasRoot, "Menu", Vector2.zero, Vector2.one, Palette.Background);
            UIFactory.LabelIn(menu, new Vector2(0.06f, 0.80f), new Vector2(0.94f, 0.95f), "SYNDROME DEFENDER", 88,
                Palette.Text, TextAnchor.MiddleLeft, FontStyle.Bold);
            UIFactory.LabelIn(menu, new Vector2(0.06f, 0.72f), new Vector2(0.94f, 0.81f),
                "Protect a logical qubit with the surface code. Read the syndrome, find the errors, and beat a real decoder.",
                30, Palette.TextDim, TextAnchor.UpperLeft);

            var listPanel = UIFactory.Panel(menu, "Levels", new Vector2(0.06f, 0.12f), new Vector2(0.58f, 0.70f), Palette.Panel);
            levelList = UIFactory.Rect(listPanel, "List", Vector2.zero, Vector2.one);
            UIFactory.VStack(levelList.gameObject, 10, 22);

            var right = UIFactory.Panel(menu, "Right", new Vector2(0.61f, 0.12f), new Vector2(0.94f, 0.70f), Palette.Panel);
            UIFactory.VStack(right.gameObject, 18, 28);
            var about = UIFactory.Label(right,
                "<b>How it works</b>\n\nEach round, noise flips some hidden qubits. You only see which <b>checks</b> light up: the <i>syndrome</i>.\n\n" +
                "Mark corrections, then compare your answer with a <b>Minimum-Weight Perfect Matching</b> decoder.\n\n" +
                "Syndromes come from a real <b>Qiskit</b> stabilizer circuit on the Aer simulator.",
                24, Palette.Text);
            UIFactory.Flexible(about, -1, 1);
            rivalBtn = UIFactory.Button(right, "", ToggleRival, Palette.Button, 26, 64);
            RefreshRivalButton();
            UIFactory.Button(right, "Threshold Lab", () => ShowThreshold(false), Palette.ButtonPrimary, 28, 70);
            retryBtn = UIFactory.Button(right, "Retry connection", LoadLevels, Palette.Button, 24, 56);

            menuStatus = UIFactory.LabelIn(menu, new Vector2(0.06f, 0.01f), new Vector2(0.94f, 0.11f), "", 22,
                Palette.TextDim, TextAnchor.MiddleLeft);

            // ---------- HUD (top bar + bottom bar) ----------
            hud = UIFactory.Rect(canvasRoot, "HUD", Vector2.zero, Vector2.one);
            var top = UIFactory.Panel(hud, "Top", new Vector2(0, 0.85f), new Vector2(1, 1), Palette.Panel);
            levelTitle = UIFactory.LabelIn(top, new Vector2(0.02f, 0.45f), new Vector2(0.6f, 0.95f), "", 40, Palette.Text,
                TextAnchor.MiddleLeft, FontStyle.Bold);
            lessonText = UIFactory.LabelIn(top, new Vector2(0.02f, 0.05f), new Vector2(0.75f, 0.48f), "", 24, Palette.TextDim,
                TextAnchor.MiddleLeft);
            roundText = UIFactory.LabelIn(top, new Vector2(0.6f, 0.45f), new Vector2(0.78f, 0.95f), "", 30, Palette.Text,
                TextAnchor.MiddleRight);
            scoreText = UIFactory.LabelIn(top, new Vector2(0.80f, 0.1f), new Vector2(0.98f, 0.95f), "", 34, Palette.Text,
                TextAnchor.MiddleRight, FontStyle.Bold);

            var bottomBar = UIFactory.Rect(hud, "Bottom", new Vector2(0.01f, 0.015f), new Vector2(0.61f, 0.115f));
            liveText = UIFactory.LabelIn(bottomBar, new Vector2(0, 0), new Vector2(0.5f, 1), "", 24, Palette.Text, TextAnchor.MiddleLeft);
            var buttons = UIFactory.Rect(bottomBar, "Buttons", new Vector2(0.5f, 0.05f), new Vector2(1, 0.95f));
            UIFactory.HStack(buttons.gameObject, 12);
            UIFactory.Button(buttons, "Menu", ShowMenu, Palette.Button, 24);
            clearBtn = UIFactory.Button(buttons, "Clear", ClearMarks, Palette.Button, 24);
            submitBtn = UIFactory.Button(buttons, "Submit", Submit, Palette.ButtonPrimary, 26);

            // ---------- Side panel (instructions / results) ----------
            side = UIFactory.Panel(canvasRoot, "Side", new Vector2(0.63f, 0.02f), new Vector2(0.99f, 0.83f), Palette.Panel);
            UIFactory.VStack(side.gameObject, 18, 30);
            sideTitle = UIFactory.Label(side, "", 38, Palette.Text, TextAnchor.UpperLeft, FontStyle.Bold);
            sideBody = UIFactory.Label(side, "", 24, Palette.Text);
            UIFactory.Flexible(sideBody, -1, 1);
            sideStats = UIFactory.Label(side, "", 22, Palette.TextDim);
            nextBtn = UIFactory.Button(side, "Next round ►", OnNext, Palette.ButtonPrimary, 28, 72);

            // ---------- Threshold Lab ----------
            threshold = UIFactory.Panel(canvasRoot, "Threshold", Vector2.zero, Vector2.one, Palette.Background);
            UIFactory.LabelIn(threshold, new Vector2(0.05f, 0.86f), new Vector2(0.95f, 0.97f), "THRESHOLD LAB", 60, Palette.Text,
                TextAnchor.MiddleLeft, FontStyle.Bold);
            labSubtitle = UIFactory.LabelIn(threshold, new Vector2(0.05f, 0.80f), new Vector2(0.95f, 0.87f),
                "", 28, Palette.TextDim);
            var chartBox = UIFactory.Panel(threshold, "ChartBox", new Vector2(0.04f, 0.06f), new Vector2(0.62f, 0.78f), Palette.Panel);
            chartArea = UIFactory.Rect(chartBox, "Chart", Vector2.zero, Vector2.one);
            chartArea.offsetMin = new Vector2(130, 110);
            chartArea.offsetMax = new Vector2(-110, -60);
            var info = UIFactory.Panel(threshold, "Info", new Vector2(0.64f, 0.18f), new Vector2(0.96f, 0.78f), Palette.Panel);
            chartInfo = UIFactory.LabelIn(info, new Vector2(0.06f, 0.04f), new Vector2(0.94f, 0.96f), "", 25, Palette.Text);
            var back = UIFactory.Rect(threshold, "Back", new Vector2(0.64f, 0.06f), new Vector2(0.96f, 0.15f));
            UIFactory.HStack(back.gameObject, 12);
            UIFactory.Button(back, "◄ Back", ShowMenu, Palette.Button, 26);
            UIFactory.Button(back, "Bit-flip", () => ShowThreshold(false), Palette.ButtonPrimary, 24);
            UIFactory.Button(back, "Basic vs Smart", () => ShowThreshold(true), Palette.ButtonPrimary, 24);
        }
    }
}
