// Makes sure the game starts no matter which scene is open when you press Play.
using UnityEngine;

namespace SyndromeDefender.Game
{
    public static class Bootstrap
    {
        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static void Boot()
        {
            if (Object.FindAnyObjectByType<GameManager>() != null) return;
            new GameObject("Syndrome Defender").AddComponent<GameManager>();
        }
    }
}
