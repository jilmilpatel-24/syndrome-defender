// Draws the surface code and handles clicks on qubits.
//
// World layout: data qubit (x=col, y=row) is drawn at world (col, -row), so row 0 is on top.
// Bulk checks are unit squares between 4 qubits; boundary checks are half discs on the edge.
using System;
using System.Collections.Generic;
using SyndromeDefender.Api;
using UnityEngine;
using UnityEngine.EventSystems;

namespace SyndromeDefender.Game
{
    public class BoardView : MonoBehaviour
    {
        public event Action<int> QubitClicked;       // left click
        public event Action<int> QubitRightClicked;  // right click
        public bool InputEnabled = true;

        public int Distance { get; private set; }
        public Layout Layout { get; private set; }

        readonly Dictionary<int, QubitView> qubits = new();
        readonly Dictionary<int, CheckView> checks = new();
        Camera cam;
        QubitView hovered;

        public static Vector3 ToWorld(float x, float y) => new Vector3(x, -y, 0f);

        public void Build(Layout layout)
        {
            Clear();
            Layout = layout;
            Distance = layout.distance;
            int d = layout.distance;

            foreach (var c in layout.checks)
            {
                var go = new GameObject($"Check {c.id} ({c.kind})");
                go.transform.SetParent(transform, false);
                var sr = go.AddComponent<SpriteRenderer>();
                sr.sortingOrder = 0;

                bool bulk = c.qubits.Length == 4;
                if (bulk)
                {
                    sr.sprite = SpriteFactory.RoundedSquare(0.08f);
                    go.transform.localPosition = ToWorld(c.x, c.y);
                    go.transform.localScale = Vector3.one * 0.97f;
                }
                else
                {
                    // half disc sitting on the edge between its two qubits, bulging outward
                    sr.sprite = SpriteFactory.HalfDisc();
                    float angle; Vector3 pos;
                    if (c.y < 0) { pos = ToWorld(c.x, 0); angle = 0; }             // top edge, bulge up
                    else if (c.y > d - 1) { pos = ToWorld(c.x, d - 1); angle = 180; } // bottom edge
                    else if (c.x < 0) { pos = ToWorld(0, c.y); angle = 90; }        // left edge
                    else { pos = ToWorld(d - 1, c.y); angle = -90; }                // right edge
                    go.transform.localPosition = pos;
                    go.transform.localRotation = Quaternion.Euler(0, 0, angle);
                    go.transform.localScale = Vector3.one * 0.97f;
                }

                var view = go.AddComponent<CheckView>();
                view.Init(c, sr);
                checks[c.id] = view;
            }

            foreach (var q in layout.data_qubits)
            {
                var go = new GameObject($"Qubit {q.id}");
                go.transform.SetParent(transform, false);
                go.transform.localPosition = ToWorld(q.x, q.y);
                var view = go.AddComponent<QubitView>();
                view.Init(q.id);
                qubits[q.id] = view;
            }
        }

        public void Clear()
        {
            foreach (Transform child in transform) Destroy(child.gameObject);
            qubits.Clear();
            checks.Clear();
            hovered = null;
        }

        public void SetCheckLit(int id, bool lit)
        {
            if (checks.TryGetValue(id, out var c)) c.SetLit(lit);
        }

        public void SetMark(int qubit, string mark)
        {
            if (qubits.TryGetValue(qubit, out var q)) q.SetMark(mark);
        }

        /// After submitting: show where the real errors were and what the decoder did.
        public void Reveal(string[] trueLabels, int[] decoderX, int[] decoderZ)
        {
            var dx = new HashSet<int>(decoderX ?? Array.Empty<int>());
            var dz = new HashSet<int>(decoderZ ?? Array.Empty<int>());
            foreach (var kv in qubits)
            {
                string truth = trueLabels != null && kv.Key < trueLabels.Length ? trueLabels[kv.Key] : "I";
                bool x = dx.Contains(kv.Key), z = dz.Contains(kv.Key);
                string dec = x && z ? "Y" : x ? "X" : z ? "Z" : "";
                kv.Value.Reveal(truth == "I" ? "" : truth, dec);
            }
        }

        public Bounds BoardBounds()
        {
            float d = Distance;
            var b = new Bounds(new Vector3((d - 1) / 2f, -(d - 1) / 2f, 0), new Vector3(d + 0.2f, d + 0.2f, 0));
            return b;
        }

        void Update()
        {
            if (cam == null) cam = Camera.main;
            if (cam == null || qubits.Count == 0) return;

            bool overUI = EventSystem.current != null && EventSystem.current.IsPointerOverGameObject();
            QubitView hit = null;
            if (!overUI && InputEnabled)
            {
                Vector3 w = cam.ScreenToWorldPoint(Input.mousePosition);
                var col = Physics2D.OverlapPoint(new Vector2(w.x, w.y));
                if (col != null) hit = col.GetComponent<QubitView>();
            }

            if (hit != hovered)
            {
                if (hovered != null) hovered.SetHover(false);
                hovered = hit;
                if (hovered != null) hovered.SetHover(true);
            }

            if (hit == null) return;
            if (Input.GetMouseButtonDown(0)) QubitClicked?.Invoke(hit.Id);
            else if (Input.GetMouseButtonDown(1)) QubitRightClicked?.Invoke(hit.Id);
        }
    }

    // ------------------------------------------------------------------
    public class CheckView : MonoBehaviour
    {
        public CheckInfo Info { get; private set; }
        SpriteRenderer sr;
        bool lit;
        float phase;

        public void Init(CheckInfo info, SpriteRenderer renderer)
        {
            Info = info;
            sr = renderer;
            phase = UnityEngine.Random.value * 6f;
            SetLit(false);
        }

        public void SetLit(bool on)
        {
            lit = on;
            if (!on) sr.color = Info.kind == "X" ? Palette.XCheckOff : Palette.ZCheckOff;
        }

        void Update()
        {
            if (!lit) return;
            // gentle pulse so lit checks catch the eye
            float t = 0.75f + 0.25f * Mathf.Sin(Time.time * 4f + phase);
            var on = Info.kind == "X" ? Palette.XCheckOn : Palette.ZCheckOn;
            sr.color = Color.Lerp(on * 0.7f, on, t);
        }
    }

    // ------------------------------------------------------------------
    public class QubitView : MonoBehaviour
    {
        public int Id { get; private set; }
        SpriteRenderer body, truthRing, decoderBadge;
        TextMesh label, truthLabel, decoderLabel, idLabel;
        string mark = "";
        bool hover;

        const float Radius = 0.42f;

        public void Init(int id)
        {
            Id = id;
            gameObject.AddComponent<CircleCollider2D>().radius = Radius * 0.6f;

            body = MakeSprite("Body", SpriteFactory.Circle(), Radius, 2);
            label = MakeText("Mark", transform, Vector3.zero, 0.07f, 4, Palette.Background);

            idLabel = MakeText("Id", transform, new Vector3(-0.33f, -0.33f, 0), 0.018f, 4, Palette.TextDim);
            idLabel.text = id.ToString();

            truthRing = MakeSprite("TruthRing", SpriteFactory.Ring(0.1f), Radius * 1.45f, 1);
            truthRing.color = Palette.TrueError;
            truthLabel = MakeText("TruthLabel", transform, new Vector3(-0.36f, 0.33f, 0), 0.035f, 6, Palette.TrueError);

            decoderBadge = MakeSprite("DecoderBadge", SpriteFactory.Circle(), 0.26f, 5);
            decoderBadge.transform.localPosition = new Vector3(0.27f, 0.27f, 0);
            decoderBadge.color = Palette.Decoder;
            decoderLabel = MakeText("DecoderLabel", decoderBadge.transform, Vector3.zero, 0.11f, 6, Palette.Background);

            HideReveal();
            Refresh();
        }

        public void SetMark(string m) { mark = m ?? ""; Refresh(); }
        public void SetHover(bool h) { hover = h; Refresh(); }

        public void Reveal(string truth, string decoder)
        {
            truthRing.enabled = truth != "";
            truthLabel.text = truth;
            decoderBadge.enabled = decoder != "";
            decoderLabel.text = decoder;
        }

        void HideReveal()
        {
            truthRing.enabled = false;
            truthLabel.text = "";
            decoderBadge.enabled = false;
            decoderLabel.text = "";
        }

        void Refresh()
        {
            var baseColor = Palette.ForMark(mark);
            body.color = hover && mark == "" ? Palette.QubitHover : baseColor;
            transform.localScale = Vector3.one * (hover ? 1.1f : 1f);
            label.text = mark;
            label.color = mark == "" ? Palette.Background : Color.white;
        }

        SpriteRenderer MakeSprite(string name, Sprite sprite, float size, int order)
        {
            var go = new GameObject(name);
            go.transform.SetParent(transform, false);
            go.transform.localScale = Vector3.one * size;
            var sr = go.AddComponent<SpriteRenderer>();
            sr.sprite = sprite;
            sr.sortingOrder = order;
            return sr;
        }

        static Font font;

        public static TextMesh MakeText(string name, Transform parent, Vector3 pos, float charSize, int order, Color color)
        {
            if (font == null) font = Resources.GetBuiltinResource<Font>("LegacyRuntime.ttf");
            var go = new GameObject(name);
            go.transform.SetParent(parent, false);
            go.transform.localPosition = pos;
            var tm = go.AddComponent<TextMesh>();
            tm.font = font;
            tm.fontSize = 64;
            tm.characterSize = charSize;
            tm.anchor = TextAnchor.MiddleCenter;
            tm.alignment = TextAlignment.Center;
            tm.fontStyle = FontStyle.Bold;
            tm.color = color;
            var mr = go.GetComponent<MeshRenderer>();
            mr.sharedMaterial = font.material;
            mr.sortingOrder = order;
            return tm;
        }
    }
}
