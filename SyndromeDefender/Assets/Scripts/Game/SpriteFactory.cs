// Generates simple anti-aliased shapes at runtime so the game needs no art files.
// Every sprite is 1 world unit across (pixelsPerUnit = texture size).
// Artists can later swap these for real sprites in BoardView.
using System.Collections.Generic;
using UnityEngine;

namespace SyndromeDefender.Game
{
    public static class SpriteFactory
    {
        const int Size = 128;
        static readonly Dictionary<string, Sprite> Cache = new();

        public static Sprite Circle() => Get("circle", (x, y) => 0.5f - Dist(x, y, 0.5f, 0.5f), new Vector2(0.5f, 0.5f));

        public static Sprite Ring(float thickness = 0.12f) => Get("ring" + thickness, (x, y) =>
        {
            float d = Dist(x, y, 0.5f, 0.5f);
            return Mathf.Min(0.5f - d, d - (0.5f - thickness));
        }, new Vector2(0.5f, 0.5f));

        public static Sprite RoundedSquare(float radius = 0.12f) => Get("rsq" + radius, (x, y) =>
        {
            float qx = Mathf.Abs(x - 0.5f) - (0.5f - radius);
            float qy = Mathf.Abs(y - 0.5f) - (0.5f - radius);
            float outside = new Vector2(Mathf.Max(qx, 0), Mathf.Max(qy, 0)).magnitude;
            float inside = Mathf.Min(Mathf.Max(qx, qy), 0);
            return radius - (outside + inside);
        }, new Vector2(0.5f, 0.5f));

        /// Half disc of diameter 1 whose flat edge is at the bottom; pivot = centre of the flat edge.
        /// Rotate it so the round side points away from the board.
        public static Sprite HalfDisc() => Get("half", (x, y) =>
        {
            float d = 0.5f - Dist(x, y, 0.5f, 0f);
            return Mathf.Min(d, y);
        }, new Vector2(0.5f, 0f), height: 0.5f);

        delegate float Sdf(float x, float y);

        static Sprite Get(string key, Sdf sdf, Vector2 pivot, float height = 1f)
        {
            if (Cache.TryGetValue(key, out var s) && s != null) return s;
            int w = Size, h = Mathf.RoundToInt(Size * height);
            var tex = new Texture2D(w, h, TextureFormat.RGBA32, false)
            {
                wrapMode = TextureWrapMode.Clamp,
                filterMode = FilterMode.Bilinear,
            };
            var px = new Color32[w * h];
            float aa = 1.5f / Size;
            for (int j = 0; j < h; j++)
            for (int i = 0; i < w; i++)
            {
                float u = (i + 0.5f) / Size, v = (j + 0.5f) / Size;
                float a = Mathf.Clamp01(sdf(u, v) / aa + 0.5f);
                px[j * w + i] = new Color32(255, 255, 255, (byte)(a * 255));
            }
            tex.SetPixels32(px);
            tex.Apply();
            s = Sprite.Create(tex, new Rect(0, 0, w, h), pivot, Size);
            s.name = key;
            Cache[key] = s;
            return s;
        }

        static float Dist(float x, float y, float cx, float cy) => Mathf.Sqrt((x - cx) * (x - cx) + (y - cy) * (y - cy));
    }
}
