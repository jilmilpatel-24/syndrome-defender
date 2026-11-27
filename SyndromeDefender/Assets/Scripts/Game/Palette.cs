// All game colours in one place so the team can restyle quickly.
using UnityEngine;

namespace SyndromeDefender.Game
{
    public static class Palette
    {
        public static readonly Color Background = Hex("0E1320");
        public static readonly Color Panel = Hex("171E2E", 0.94f);
        public static readonly Color PanelLight = Hex("222B40");
        public static readonly Color Text = Hex("E8ECF4");
        public static readonly Color TextDim = Hex("9AA4B8");

        // X-checks (detect Z errors) are blue, Z-checks (detect X errors) are amber
        public static readonly Color XCheckOff = Hex("19294A");
        public static readonly Color XCheckOn = Hex("4F9DFF");
        public static readonly Color ZCheckOff = Hex("3A2A16");
        public static readonly Color ZCheckOn = Hex("FFB23F");

        public static readonly Color Qubit = Hex("DCE3F0");
        public static readonly Color QubitHover = Hex("FFFFFF");
        public static readonly Color MarkX = Hex("FF6B6B");
        public static readonly Color MarkZ = Hex("B57BFF");
        public static readonly Color MarkY = Hex("4ADE80");

        public static readonly Color TrueError = Hex("FF3B5C");
        public static readonly Color Decoder = Hex("22D3EE");

        public static readonly Color Good = Hex("4ADE80");
        public static readonly Color Bad = Hex("FF5C7A");
        public static readonly Color Warn = Hex("FFC857");

        public static readonly Color Button = Hex("2D3A57");
        public static readonly Color ButtonPrimary = Hex("3B82F6");

        public static Color ForMark(string m) => m switch
        {
            "X" => MarkX,
            "Z" => MarkZ,
            "Y" => MarkY,
            _ => Qubit,
        };

        public static Color Hex(string hex, float alpha = 1f)
        {
            ColorUtility.TryParseHtmlString("#" + hex, out var c);
            c.a = alpha;
            return c;
        }
    }
}
