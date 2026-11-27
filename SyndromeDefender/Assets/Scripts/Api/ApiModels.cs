// Data classes that mirror the JSON sent by the Python backend.
// Field names must match the JSON keys exactly (JsonUtility is strict).
using System;

namespace SyndromeDefender.Api
{
    [Serializable] public class DataQubit { public int id; public float x; public float y; }

    [Serializable]
    public class CheckInfo
    {
        public int id;
        public string kind;   // "X" or "Z"
        public float x;
        public float y;
        public int[] qubits;
    }

    [Serializable]
    public class Layout
    {
        public int distance;
        public int num_data;
        public DataQubit[] data_qubits;
        public CheckInfo[] checks;
        public int[] logical_x_qubits;
        public int[] logical_z_qubits;
    }

    [Serializable]
    public class RoundParams
    {
        public int distance;
        public float p;
        public string mode;   // "bitflip" | "phaseflip" | "depolarizing"
        public float measurement_error;
        public int min_errors;
    }

    [Serializable]
    public class RoundResponse
    {
        public string round_id;
        public int level;
        public RoundParams @params;
        public string backend;
        public int[] lit_checks;
        public Layout layout;
    }

    [Serializable] public class SubmitRequest { public int[] x_flips; public int[] z_flips; public string opponent; }

    [Serializable]
    public class JudgeResult
    {
        public bool success;
        public string outcome;   // "saved" | "checks_still_lit" | "logical_error"
        public int[] remaining_lit_checks;
        public bool x_logical_flip;
        public bool z_logical_flip;
        public int[] x_flips;
        public int[] z_flips;
        public int num_flips;
    }

    [Serializable] public class TrueError { public int[] x; public int[] z; public string[] labels; }

    [Serializable]
    public class SubmitResponse
    {
        public string round_id;
        public string opponent;          // "basic" | "smart"
        public int y_total;              // Y errors that really happened this round
        public int y_caught;             // ...that the player marked as Y
        public int y_caught_by_decoder;  // ...that the decoder fixed as Y
        public JudgeResult player;
        public JudgeResult decoder;
        public string verdict;   // "player_beat_decoder" | "decoder_won" | "both_saved" | "both_failed"
        public TrueError true_error;
        public int[] true_syndrome;
    }

    [Serializable]
    public class LevelInfo
    {
        public int id;
        public string name;
        public int distance;
        public string mode;
        public float p;
        public float measurement_error;
        public string lesson;
    }

    [Serializable] public class LevelsResponse { public LevelInfo[] levels; }

    [Serializable]
    public class ThresholdRequest
    {
        public int[] distances;
        public float[] physical_error_rates;
        public string mode;
        public int shots;
        public string[] decoders;
    }

    [Serializable] public class Curve { public int distance; public string decoder; public float[] logical_error_rate; }

    [Serializable]
    public class ThresholdResponse
    {
        public string mode;
        public int shots;
        public float[] physical_error_rate;
        public Curve[] curves;
    }
}
