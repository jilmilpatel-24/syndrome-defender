// Talks to the Python backend (FastAPI) over HTTP.
// Start the backend first:  uvicorn syndrome_defender.server:app --reload --port 8000
using System;
using System.Collections;
using System.Text;
using UnityEngine;
using UnityEngine.Networking;

namespace SyndromeDefender.Api
{
    public class BackendClient : MonoBehaviour
    {
        [Tooltip("Where the Python backend is running")]
        public string baseUrl = "http://127.0.0.1:8000";

        [Tooltip("Seconds before a request is considered failed")]
        public int timeoutSeconds = 60;

        public IEnumerator Get<T>(string path, Action<T> onOk, Action<string> onFail)
        {
            using var req = UnityWebRequest.Get(baseUrl + path);
            req.timeout = timeoutSeconds;
            yield return req.SendWebRequest();
            Handle(req, onOk, onFail);
        }

        public IEnumerator Post<T>(string path, string json, Action<T> onOk, Action<string> onFail)
        {
            using var req = new UnityWebRequest(baseUrl + path, "POST");
            req.uploadHandler = new UploadHandlerRaw(Encoding.UTF8.GetBytes(json));
            req.downloadHandler = new DownloadHandlerBuffer();
            req.SetRequestHeader("Content-Type", "application/json");
            req.timeout = timeoutSeconds;
            yield return req.SendWebRequest();
            Handle(req, onOk, onFail);
        }

        static void Handle<T>(UnityWebRequest req, Action<T> onOk, Action<string> onFail)
        {
            if (req.result != UnityWebRequest.Result.Success)
            {
                string body = req.downloadHandler != null ? req.downloadHandler.text : "";
                onFail?.Invoke($"{req.error} {body}".Trim());
                return;
            }
            T data;
            try
            {
                data = JsonUtility.FromJson<T>(req.downloadHandler.text);
            }
            catch (Exception e)
            {
                onFail?.Invoke("Bad JSON from backend: " + e.Message);
                return;
            }
            onOk?.Invoke(data);
        }
    }
}
