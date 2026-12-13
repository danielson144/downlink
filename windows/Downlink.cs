using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net.Http;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: System.Reflection.AssemblyTitle("Downlink")]
[assembly: System.Reflection.AssemblyProduct("Downlink")]

static class Downlink {
    static readonly RegistryKey prefs = Registry.CurrentUser.CreateSubKey(@"Software\Downlink");
    static bool Quick { get { return (int)prefs.GetValue("Quick", 0) == 1; } }
    static bool Lucent { get { return (int)prefs.GetValue("PreferLucent", 1) == 1; } }

    static void Open(string fragment) {
        string url = "http://downlink/" + fragment;
        string browser = prefs.GetValue("LucentPath") as string;
        if (Lucent && File.Exists(browser)) {
            Process.Start(new ProcessStartInfo(browser, url) { UseShellExecute = false });
        } else Process.Start(new ProcessStartInfo(url) { UseShellExecute = true });
    }

    static void Settings() {
        var form = new Form {
            Text = "Downlink Settings", ClientSize = new Size(470,215),
            StartPosition = FormStartPosition.CenterScreen, MaximizeBox = false,
            FormBorderStyle = FormBorderStyle.FixedDialog,
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath),
            Font = new Font("Segoe UI",10), BackColor = Color.FromArgb(17,22,29), ForeColor = Color.White
        };
        var quick = new CheckBox { Text = "Start .torrent files immediately in the default folder",
            AutoSize = true, Left = 20, Top = 22, Checked = Quick };
        var browser = new CheckBox { Text = "Open in Lucent when available", AutoSize = true,
            Left = 20, Top = 98, Checked = Lucent };
        var save = new Button { Text = "Save", Left = 340, Top = 154, Width = 108, Height = 38,
            BackColor = Color.Turquoise, ForeColor = Color.Black, FlatStyle = FlatStyle.Flat };
        save.Click += delegate {
            prefs.SetValue("Quick", quick.Checked ? 1 : 0);
            prefs.SetValue("PreferLucent", browser.Checked ? 1 : 0);
            form.Close();
        };
        form.Controls.AddRange(new Control[] { quick, browser, save, new Label {
            Text = "Leave unchecked to review first. Magnets always open for review.",
            Left = 20, Top = 53, Width = 430, Height = 43, ForeColor = Color.LightGray } });
        form.AcceptButton = save;
        Application.Run(form);
    }

    static string Send(string source) {
        using (var client = new HttpClient(new HttpClientHandler { AllowAutoRedirect = false, UseProxy = false }))
        using (var body = new MultipartFormDataContent()) {
            if (source.StartsWith("magnet:?", StringComparison.OrdinalIgnoreCase)) {
                body.Add(new StringContent(source), "magnet");
            } else {
                if (!Regex.IsMatch(source, @"\A[a-zA-Z]:\\[^:]+\.torrent\z", RegexOptions.IgnoreCase))
                    throw new InvalidDataException("Choose a local .torrent file or magnet link.");
                using (var stream = File.OpenRead(source)) {
                    if (stream.Length < 1 || stream.Length >= 5*1024*1024)
                        throw new InvalidDataException("Choose a nonempty file under 5 MiB.");
                    body.Add(new ByteArrayContent(new BinaryReader(stream).ReadBytes((int)stream.Length)), "file", "input.torrent");
                }
                if (Quick) body.Add(new StringContent("true"), "quick");
            }
            var path = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                    "Downlink", "launcher.key");
            var secret = ProtectedData.Unprotect(File.ReadAllBytes(path), null, DataProtectionScope.CurrentUser);
            client.DefaultRequestHeaders.Authorization = new System.Net.Http.Headers.AuthenticationHeaderValue(
                "Bearer", Encoding.UTF8.GetString(secret));
            client.Timeout = TimeSpan.FromSeconds(30);
            var result = client.PostAsync("http://127.0.0.1:8798/api/v1/launch", body).GetAwaiter().GetResult();
            if (!result.IsSuccessStatusCode) {
                switch ((int)result.StatusCode) {
                    case 409: throw new InvalidDataException("Check Downlink for a duplicate or unavailable destination.");
                    case 422: case 413: throw new InvalidDataException("Invalid, oversized or unsupported torrent or magnet.");
                    case 429: throw new InvalidDataException("Finish an open review or try again in ten minutes.");
                    default: throw new InvalidDataException("Downlink rejected the request (" + (int)result.StatusCode + "). Check dashboard access.");
                }
            }
            string json = result.Content.ReadAsStringAsync().GetAwaiter().GetResult();
            var match = Regex.Match(json, "\"ticket\"\\s*:\\s*\"([a-f0-9]{64})\"");
            if (match.Success) return "#review=" + match.Groups[1].Value;
            match = Regex.Match(json, "\"id\"\\s*:\\s*\"([a-f0-9]{40})\"");
            if (match.Success) return "#" + match.Groups[1].Value;
            throw new InvalidDataException("Check the dashboard for the transfer before trying again.");
        }
    }

    [STAThread]
    static int Main(string[] args) {
        Application.EnableVisualStyles();
        try {
            if (args.Length == 0) Settings();
            else if (args.Length == 1) Open(Send(args[0]));
            else throw new InvalidDataException("Open one file or magnet at a time.");
            return 0;
        } catch (Exception e) {
            MessageBox.Show(e is InvalidDataException ? e.Message :
                "Could not open Downlink. Check the dashboard and launcher installation before retrying.",
                "Downlink", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return 1;
        }
    }
}
