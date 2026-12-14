// 初回セットアップの窓。上から順に確かめ、足りないものだけを用意する(何度実行してもよい)。
//
// 管理者の権限が要るもの(WSL の導入、ファイアウォールの許可)と、WSL の設定の変更は、
// その場で利用者に確認してから行う。管理者の権限は、Windows の確認画面(UAC)で利用者が与える。
using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

class SetupForm : Form
{
    const string RuleName = "voice-assistant-server";
    const string Title = "音声アシスタントのサーバー: セットアップ";

    readonly Tray tray;
    readonly TextBox log = new TextBox();
    readonly Button run = new Button();
    DateTime lastProgress = DateTime.MinValue;

    public SetupForm(Tray tray)
    {
        this.tray = tray;
        Text = Title;
        ClientSize = new Size(760, 480);
        StartPosition = FormStartPosition.CenterScreen;

        Label intro = new Label();
        intro.Text = "PC を音声アシスタントのサーバーにします。足りないものだけを用意するので、何度実行しても構いません。\n"
            + "初回は約 30GB をダウンロードします。NVIDIA の GPU とドライバーが必要です。";
        intro.SetBounds(12, 10, 736, 40);
        intro.Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right;

        log.Multiline = true;
        log.ReadOnly = true;
        log.ScrollBars = ScrollBars.Vertical;
        log.Font = new Font("MS Gothic", 9f);
        log.SetBounds(12, 54, 736, 374);
        log.Anchor = AnchorStyles.Top | AnchorStyles.Bottom | AnchorStyles.Left | AnchorStyles.Right;

        run.Text = "セットアップを始める";
        run.SetBounds(12, 438, 180, 30);
        run.Anchor = AnchorStyles.Bottom | AnchorStyles.Left;
        run.Click += delegate { Begin(); };

        Controls.Add(intro);
        Controls.Add(log);
        Controls.Add(run);
    }

    // --- 画面 -----------------------------------------------------------

    void Log(string line)
    {
        // 取得の進み具合(% の付いた行)は大量に出るので、間引く
        line = Regex.Replace(line, @"\x1B\[[0-9;?]*[A-Za-z]", "").TrimEnd();
        if (line.Length == 0) return;
        if (line.Contains("%") && (DateTime.UtcNow - lastProgress).TotalSeconds < 2) return;
        if (line.Contains("%")) lastProgress = DateTime.UtcNow;
        try
        {
            BeginInvoke((MethodInvoker)delegate
            {
                if (log.TextLength > 200000) log.Clear();
                log.AppendText(line + "\r\n");
            });
        }
        catch (InvalidOperationException) { }   // 窓が閉じられた
    }

    T Ask<T>(Func<T> question)
    {
        return (T)Invoke(question);
    }

    bool Confirm(string text)
    {
        return Ask(delegate
        {
            return MessageBox.Show(this, text, Title, MessageBoxButtons.YesNo, MessageBoxIcon.Question)
                == DialogResult.Yes;
        });
    }

    void Begin()
    {
        run.Enabled = false;
        tray.SetBusy(true);
        Thread worker = new Thread(delegate()
        {
            string error = null;
            try { Steps(); }
            catch (AppError e) { error = e.Message; }
            catch (Exception e) { error = e.ToString(); }
            if (error != null) Log("\r\n中断しました: " + error);
            try
            {
                BeginInvoke((MethodInvoker)delegate { run.Enabled = true; });
            }
            catch (InvalidOperationException) { }
            tray.SetBusy(false);
        });
        worker.IsBackground = true;
        worker.Start();
    }

    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        // 作業中に閉じても、裏で続ける(隠すだけ)
        if (!run.Enabled && e.CloseReason == CloseReason.UserClosing)
        {
            e.Cancel = true;
            Hide();
        }
        base.OnFormClosing(e);
    }

    // --- 手順 -----------------------------------------------------------

    void Steps()
    {
        Log("1. WSL と " + Settings.Distro + " を確かめます。");
        if (!Wsl.Installed())
        {
            InstallWsl();
            return;
        }

        Log("2. WSL のネットワークの設定を確かめます。");
        if (!Mirrored()) return;

        Log("3. GPU を確かめます。");
        if (!Wsl.Sh("nvidia-smi >/dev/null", 60000).Ok)
            throw new AppError("WSL の中から GPU が見えません。Windows に NVIDIA のドライバーを入れてから、やり直してください。"
                + "GPU が無い PC での動かし方は、手順書の「GPU が無い場合」にあります。");

        Log("4. サーバーの設定ファイルを、WSL の " + Wsl.Dir + " に置きます。");
        Wsl.WriteResource("docker-compose.yml", "docker-compose.yml");
        Wsl.WriteResource("asr.Dockerfile", "asr/Dockerfile");
        Wsl.WriteResource("asr.app.py", "asr/app.py");
        Wsl.WriteResource("setup-docker.sh", "setup-docker.sh");

        Log("5. Docker を確かめます。");
        if (!Wsl.Sh("command -v docker >/dev/null && docker compose version >/dev/null"
                + " && command -v nvidia-ctk >/dev/null", 60000).Ok)
        {
            Log("Docker と NVIDIA Container Toolkit を導入します…");
            if (!Wsl.Sh("bash " + Wsl.Dir + "/setup-docker.sh", 3600 * 1000, Log).Ok)
                throw new AppError("Docker を導入できません(上の記録を見てください)");
        }

        Log("6. コンテナを用意して起動します(初回は約 20GB の取得で、時間がかかります)…");
        Wsl.BuildAndStart(Log);

        Log("7. LLM のモデルを確かめます。");
        Wsl.PullModel(Settings.Model, Log);

        Log("8. ファイアウォールを確かめます。");
        Firewall();

        Settings.Set("SetupDone", "1");
        Settings.Autostart = true;
        Log("\r\n終わりました。サーバーは動いています。ログオン時に、このアプリが起動するよう登録しました。");
        Log("端末の config.local.json に書く、この PC のアドレス: " + Addresses());
        Log("この窓は閉じて構いません。オンオフは、タスクトレイ(画面右下)のアイコンを右クリックします。");
    }

    void InstallWsl()
    {
        if (!Confirm("WSL の " + Settings.Distro + " が入っていません。導入しますか?\n\n"
                + "「はい」を押すと、Windows の確認画面のあと、導入が始まります(wsl --install -d " + Settings.Distro + ")。\n"
                + "終わったら PC を再起動し、スタートメニューから " + Settings.Distro + " を開いて、"
                + "ユーザー名とパスワードを決めてください。\nそのあと、もう一度このセットアップを実行します。"))
        {
            Log("WSL を導入しませんでした。");
            return;
        }
        if (Elevated("wsl.exe", "--install -d " + Settings.Distro, false))
            Log("WSL の導入が終わったら、PC を再起動し、" + Settings.Distro + " の初回設定を済ませてから、もう一度実行してください。");
    }

    // LAN から WSL の中のサーバーに届くよう、WSL を「ミラーモード」にする。
    bool Mirrored()
    {
        string path = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".wslconfig");
        string text = File.Exists(path) ? File.ReadAllText(path) : "";
        if (Regex.IsMatch(text, @"^\s*networkingMode\s*=\s*mirrored\s*$", RegexOptions.Multiline | RegexOptions.IgnoreCase))
            return true;
        if (!Confirm("LAN の端末から届くようにするには、WSL を「ミラーモード」にする必要があります。\n\n"
                + path + " に networkingMode=mirrored を書き、WSL を再起動します。\n"
                + "いま WSL で動かしているものは、すべて一度止まります。\n\n変更してよいですか?"))
        {
            Log("WSL の設定を変えなかったので、ここで止めます。");
            return false;
        }
        if (Regex.IsMatch(text, @"^\s*networkingMode\s*=", RegexOptions.Multiline | RegexOptions.IgnoreCase))
            text = Regex.Replace(text, @"^\s*networkingMode\s*=.*$", "networkingMode=mirrored",
                RegexOptions.Multiline | RegexOptions.IgnoreCase);
        else if (Regex.IsMatch(text, @"^\s*\[wsl2\]\s*$", RegexOptions.Multiline | RegexOptions.IgnoreCase))
            text = Regex.Replace(text, @"^(\s*\[wsl2\]\s*)$", "$1\r\nnetworkingMode=mirrored",
                RegexOptions.Multiline | RegexOptions.IgnoreCase);
        else
            text = text.TrimEnd() + (text.Trim().Length > 0 ? "\r\n\r\n" : "") + "[wsl2]\r\nnetworkingMode=mirrored\r\n";
        File.WriteAllText(path, text);
        Wsl.Exec("wsl.exe", "--shutdown", 60000);
        Log("WSL をミラーモードにして、再起動しました。");
        return true;
    }

    void Firewall()
    {
        string current = PowerShell("(Get-NetFirewallRule -Name " + RuleName
            + " -ErrorAction SilentlyContinue | Get-NetFirewallAddressFilter).RemoteAddress -join ', '").Out.Trim();
        if (current.Length > 0)
        {
            Log("許可済みです。送信元: " + current);
            return;
        }
        string typed = Ask(delegate { return AskAddresses(); });
        if (typed == null)
        {
            Log("ファイアウォールは変えませんでした。端末から届くようにするには、もう一度セットアップを実行してください。");
            return;
        }
        // 送信元は、入力された IPv4 アドレスだけに絞る(広い範囲は受け付けない)
        StringBuilder list = new StringBuilder();
        foreach (string part in typed.Split(new char[] { ',', ' ', '、' }, StringSplitOptions.RemoveEmptyEntries))
        {
            IPAddress address;
            if (!Regex.IsMatch(part, @"^\d{1,3}(\.\d{1,3}){3}$") || !IPAddress.TryParse(part, out address)
                    || address.Equals(IPAddress.Any))
                throw new AppError("IP アドレスとして読めません: " + part);
            list.Append(list.Length > 0 ? "," : "").Append("'" + address + "'");
        }
        if (list.Length == 0) throw new AppError("IP アドレスが入力されていません");
        string script = "$n='" + RuleName + "';$d='Voice assistant server (Ollama, VOICEVOX)';"
            + "$p=11434,50021,50022;$ip=" + list + ";"
            + "New-NetFirewallRule -Name $n -DisplayName $d -Direction Inbound -Action Allow -Protocol TCP"
            + " -LocalPort $p -RemoteAddress $ip;"
            // WSL2(ミラーモード)宛ての通信を通す Hyper-V ファイアウォール。GUID は WSL を指す固定値
            + "New-NetFirewallHyperVRule -Name $n -DisplayName $d -Direction Inbound -Action Allow"
            + " -VMCreatorId '{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}' -Protocol TCP -LocalPorts $p -RemoteAddresses $ip";
        if (Elevated("powershell.exe", "-NoProfile -EncodedCommand " + Encoded(script), true))
            Log("許可しました。送信元: " + list.ToString().Replace("'", ""));
    }

    string AskAddresses()
    {
        using (Form dialog = new Form())
        {
            dialog.Text = Title;
            dialog.ClientSize = new Size(520, 190);
            dialog.FormBorderStyle = FormBorderStyle.FixedDialog;
            dialog.StartPosition = FormStartPosition.CenterParent;
            dialog.MinimizeBox = false;
            dialog.MaximizeBox = false;
            Label label = new Label();
            label.Text = "端末から届くよう、Windows のファイアウォールで受信を許可します(TCP 11434、50021、50022)。\n\n"
                + "許可する送信元の IP アドレスを入力してください。端末(Module LLM)のアドレスと、"
                + "無線の中継を使うなら重ねた M5Stack のアドレスです。複数あるときはコンマで区切ります。\n"
                + "「許可する」を押すと、Windows の確認画面が出ます。";
            label.SetBounds(12, 10, 496, 100);
            TextBox box = new TextBox();
            box.SetBounds(12, 114, 496, 24);
            Button ok = new Button();
            ok.Text = "許可する";
            ok.SetBounds(292, 150, 100, 28);
            ok.DialogResult = DialogResult.OK;
            Button skip = new Button();
            skip.Text = "あとで";
            skip.SetBounds(408, 150, 100, 28);
            skip.DialogResult = DialogResult.Cancel;
            dialog.Controls.AddRange(new Control[] { label, box, ok, skip });
            dialog.AcceptButton = ok;
            dialog.CancelButton = skip;
            return dialog.ShowDialog(this) == DialogResult.OK ? box.Text.Trim() : null;
        }
    }

    // --- 道具 -----------------------------------------------------------

    static string Encoded(string script)
    {
        return Convert.ToBase64String(Encoding.Unicode.GetBytes(script));
    }

    static Result PowerShell(string script)
    {
        return Wsl.Exec("powershell.exe", "-NoProfile -EncodedCommand " + Encoded(script), 60000);
    }

    // 管理者として実行する。Windows の確認画面で利用者が断ったら false。
    bool Elevated(string file, string args, bool hidden)
    {
        ProcessStartInfo info = new ProcessStartInfo(file, args);
        info.UseShellExecute = true;
        info.Verb = "runas";
        if (hidden) info.WindowStyle = ProcessWindowStyle.Hidden;
        try
        {
            using (Process process = Process.Start(info))
            {
                process.WaitForExit();
                if (process.ExitCode == 0) return true;
                Log("失敗しました(終了コード " + process.ExitCode + "): " + file);
                return false;
            }
        }
        catch (Win32Exception)
        {
            Log("Windows の確認画面で許可されなかったので、実行しませんでした: " + file);
            return false;
        }
    }

    static string Addresses()
    {
        StringBuilder found = new StringBuilder();
        foreach (NetworkInterface nic in NetworkInterface.GetAllNetworkInterfaces())
        {
            if (nic.OperationalStatus != OperationalStatus.Up
                    || nic.NetworkInterfaceType == NetworkInterfaceType.Loopback
                    || nic.GetIPProperties().GatewayAddresses.Count == 0) continue;
            foreach (UnicastIPAddressInformation info in nic.GetIPProperties().UnicastAddresses)
                if (info.Address.AddressFamily == AddressFamily.InterNetwork)
                    found.Append(found.Length > 0 ? "、" : "").Append(info.Address);
        }
        return found.Length > 0 ? found.ToString() : "(分かりませんでした)";
    }
}
