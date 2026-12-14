// WSL2 の中のサーバー(Docker コンテナ)を、Windows から調べる・始める・止める。
//
// WSL2 は、使っているプロセスが無くなると自動で止まり、中のコンテナも止まる。
// そこで「始める」ときは、何もしないプロセス(sleep infinity)を 1 つ動かし続ける。
//
// Windows に最初から入っているコンパイラ(C# 5)でビルドするので、新しい書き方は使わない。
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Text;
using System.Threading;
using Microsoft.Win32;

class AppError : Exception
{
    public AppError(string message) : base(message) { }
}

class Result
{
    public int Code;
    public string Out;
    public bool Ok { get { return Code == 0; } }
}

enum State { On, Off, OffFull, Partial, Busy }

// 覚えておく値は、レジストリの HKCU\Software\VoiceAssistantServer だけに置く。
static class Settings
{
    const string Key = @"Software\VoiceAssistantServer";
    const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
    const string RunName = "VoiceAssistantServer";

    public static string Get(string name, string fallback)
    {
        using (RegistryKey key = Registry.CurrentUser.OpenSubKey(Key))
        {
            object value = key == null ? null : key.GetValue(name);
            return value == null ? fallback : value.ToString();
        }
    }

    public static void Set(string name, string value)
    {
        using (RegistryKey key = Registry.CurrentUser.CreateSubKey(Key))
            key.SetValue(name, value);
    }

    public static string Distro { get { return Get("Distro", "Ubuntu"); } }
    public static string Model { get { return Get("Model", "gemma3:12b"); } }
    public static bool SetupDone { get { return Get("SetupDone", "0") == "1"; } }

    // 最後に選んだ状態: on / off / off-full
    public static string Wanted
    {
        get { return Get("Wanted", ""); }
        set { Set("Wanted", value); }
    }

    public static bool Autostart
    {
        get
        {
            using (RegistryKey key = Registry.CurrentUser.OpenSubKey(RunKey))
                return key != null && key.GetValue(RunName) != null;
        }
        set
        {
            using (RegistryKey key = Registry.CurrentUser.CreateSubKey(RunKey))
            {
                if (value)
                    key.SetValue(RunName, "\"" + Assembly.GetExecutingAssembly().Location + "\"");
                else
                    key.DeleteValue(RunName, false);
            }
        }
    }

    // このアプリが Windows に書いたものを全部消す。
    public static void RemoveAll()
    {
        Autostart = false;
        Registry.CurrentUser.DeleteSubKeyTree(Key, false);
    }
}

static class Wsl
{
    public const string Dir = "/opt/voice-assistant-server";
    // コンテナとボリュームの名前を、置き場所が変わっても同じにする
    const string Compose = "docker compose -p server -f " + Dir + "/docker-compose.yml";

    // --- プロセスの実行 -------------------------------------------------

    public static Result Exec(string file, string args, int timeoutMs, Action<string> onLine, byte[] input)
    {
        ProcessStartInfo info = new ProcessStartInfo(file, args);
        info.UseShellExecute = false;
        info.CreateNoWindow = true;
        info.RedirectStandardInput = true;
        info.RedirectStandardOutput = true;
        info.RedirectStandardError = true;
        info.StandardOutputEncoding = Encoding.UTF8;
        info.StandardErrorEncoding = Encoding.UTF8;
        info.EnvironmentVariables["WSL_UTF8"] = "1";   // wsl.exe 自身の出力も UTF-8 にする
        StringBuilder output = new StringBuilder();
        DataReceivedEventHandler collect = delegate(object sender, DataReceivedEventArgs e)
        {
            if (e.Data == null) return;
            string line = e.Data.Replace("\0", "");
            lock (output) output.AppendLine(line);
            if (onLine != null) onLine(line);
        };
        using (Process process = new Process())
        {
            process.StartInfo = info;
            process.OutputDataReceived += collect;
            process.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs e)
            {
                if (e.Data != null && onLine != null) onLine(e.Data.Replace("\0", ""));
            };
            try { process.Start(); }
            catch (Exception e) { throw new AppError(file + " を実行できません: " + e.Message); }
            process.BeginOutputReadLine();
            process.BeginErrorReadLine();
            try
            {
                if (input != null) process.StandardInput.BaseStream.Write(input, 0, input.Length);
                process.StandardInput.Close();
            }
            catch (IOException) { }
            if (!process.WaitForExit(timeoutMs))
            {
                try { process.Kill(); } catch (Exception) { }
                throw new AppError("応答がありません(" + (timeoutMs / 1000) + " 秒): " + file + " " + args);
            }
            process.WaitForExit();   // 出力を読み終えるまで待つ
            Result result = new Result();
            result.Code = process.ExitCode;
            lock (output) result.Out = output.ToString();
            return result;
        }
    }

    public static Result Exec(string file, string args, int timeoutMs)
    {
        return Exec(file, args, timeoutMs, null, null);
    }

    // WSL の中で、root としてシェルスクリプトを実行する(WSL が止まっていれば起きる)。
    // スクリプトは標準入力で渡す。引数にすると、引用符の扱いが wsl.exe で崩れるため。
    public static Result Sh(string script, int timeoutMs, Action<string> onLine)
    {
        // 全体を { } で包むのは、中のコマンド(docker など)がスクリプトの続きを
        // 標準入力として読んでしまわないようにするため。
        // 1 行目は捨て行。環境によっては .NET が標準入力の先頭に BOM を書くので、
        // それが「見つからないコマンド」になっても黙って読み飛ばされるようにする。
        byte[] input = new UTF8Encoding(false).GetBytes(
            " 2>/dev/null\nexec 2>&1\n{\n" + script.Replace("\r", "") + "\n} </dev/null\n");
        return Exec("wsl.exe", "-d " + Settings.Distro + " -u root -- sh -s", timeoutMs, onLine, input);
    }

    public static Result Sh(string script, int timeoutMs)
    {
        return Sh(script, timeoutMs, null);
    }

    // アプリに埋め込んだファイルを、WSL の中に書き出す。
    public static void WriteResource(string resource, string path)
    {
        byte[] data;
        using (Stream stream = Assembly.GetExecutingAssembly().GetManifestResourceStream(resource))
        {
            if (stream == null) throw new AppError("アプリの中に " + resource + " がありません");
            using (StreamReader reader = new StreamReader(stream, Encoding.UTF8))
                data = new UTF8Encoding(false).GetBytes(reader.ReadToEnd().Replace("\r", ""));
        }
        string target = Dir + "/" + path;
        string folder = target.Substring(0, target.LastIndexOf('/'));
        // 中身は base64 にして、スクリプトの中に埋めて渡す
        Result done = Sh("mkdir -p " + folder + " && base64 -d > " + target + " <<'END_OF_FILE'\n"
            + Convert.ToBase64String(data, Base64FormattingOptions.InsertLineBreaks) + "\nEND_OF_FILE", 30000);
        if (!done.Ok) throw new AppError(path + " を書き出せません: " + done.Out.Trim());
    }

    // --- 状態 -----------------------------------------------------------

    static bool Listed(string args)
    {
        Result list;
        try { list = Exec("wsl.exe", args, 20000); }
        catch (AppError) { return false; }   // wsl.exe が無い
        foreach (string name in list.Out.Split(new char[] { '\r', '\n', ' ' }, StringSplitOptions.RemoveEmptyEntries))
            if (name.Trim('﻿') == Settings.Distro) return true;
        return false;
    }

    public static bool Installed() { return Listed("--list --quiet"); }

    // 動いているかを調べるだけで、WSL を起こさない。
    public static bool Running() { return Listed("--list --running --quiet"); }

    public static State Status(out int running, out int total)
    {
        running = 0;
        total = 0;
        if (!Running()) return State.OffFull;
        Result counts = Sh(Compose + " ps -q --status running 2>/dev/null | wc -l\n"
            + Compose + " ps -aq 2>/dev/null | wc -l", 30000);
        string[] parts = counts.Out.Split(new char[] { '\r', '\n', ' ' }, StringSplitOptions.RemoveEmptyEntries);
        if (parts.Length >= 2)
        {
            int.TryParse(parts[0], out running);
            int.TryParse(parts[1], out total);
        }
        if (running == 0) return State.Off;
        return running == total ? State.On : State.Partial;
    }

    // GPU メモリの「使用量 / 全体」(GB)。調べられなければ空文字。
    public static string GpuMemory()
    {
        try
        {
            Result smi = Exec("nvidia-smi.exe",
                "--query-gpu=memory.used,memory.total --format=csv,noheader,nounits", 10000);
            string[] parts = smi.Out.Split(new char[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries)[0].Split(',');
            return string.Format("{0:0.0}/{1:0.0}GB", int.Parse(parts[0].Trim()) / 1024.0, int.Parse(parts[1].Trim()) / 1024.0);
        }
        catch (Exception) { return ""; }
    }

    // --- 切り替え -------------------------------------------------------

    static void KeepAwake()
    {
        if (Sh("pgrep -f '^sleep infinity$' >/dev/null", 30000).Ok) return;
        ProcessStartInfo info = new ProcessStartInfo("wsl.exe", "-d " + Settings.Distro + " --exec sleep infinity");
        // このアプリの入出力を引き継がせない(アプリを終了しても動き続けるようにする)
        info.UseShellExecute = true;
        info.WindowStyle = ProcessWindowStyle.Hidden;
        Process.Start(info).Dispose();
    }

    public static void WaitForDocker(int seconds)
    {
        DateTime deadline = DateTime.UtcNow.AddSeconds(seconds);
        while (!Sh("docker info >/dev/null 2>&1", 30000).Ok)
        {
            if (DateTime.UtcNow > deadline) throw new AppError("Docker が起動しません");
            Sh("systemctl start docker 2>/dev/null || service docker start 2>/dev/null", 30000);
            Thread.Sleep(2000);
        }
    }

    public static void Start()
    {
        Sh("true", 60000);   // WSL を起こす
        KeepAwake();
        WaitForDocker(60);
        Result up = Sh(Compose + " up -d", 300000);
        if (!up.Ok) throw new AppError("コンテナを起動できません: " + Tail(up.Out));
        Settings.Wanted = "on";
    }

    public static void Stop(bool full)
    {
        if (Running())
        {
            Result stop = Sh(Compose + " stop", 120000);
            if (!stop.Ok && !full) throw new AppError("コンテナを止められません: " + Tail(stop.Out));
            // このディストリビューションだけを止める(ほかの WSL には触らない)
            if (full) Exec("wsl.exe", "--terminate " + Settings.Distro, 60000);
        }
        Settings.Wanted = full ? "off-full" : "off";
    }

    // 初回セットアップ用: イメージの取得とビルドも行う。進み具合を 1 行ずつ渡す。
    public static void BuildAndStart(Action<string> onLine)
    {
        Sh("true", 60000);
        KeepAwake();
        WaitForDocker(60);
        Result up = Sh(Compose + " --progress plain up -d --build", 3 * 3600 * 1000, onLine);
        if (!up.Ok) throw new AppError("コンテナを起動できません(上の記録を見てください)");
        Settings.Wanted = "on";
    }

    public static void PullModel(string model, Action<string> onLine)
    {
        for (int i = 0; i < 30 && !Sh(Compose + " exec -T ollama ollama list >/dev/null", 30000).Ok; i++)
            Thread.Sleep(2000);
        if (Sh(Compose + " exec -T ollama ollama list | grep -q '^" + model + "[[:space:]]'", 30000).Ok)
        {
            onLine("LLM のモデル " + model + " は取得済みです。");
            return;
        }
        onLine("LLM のモデル " + model + " を取得します(約 8GB)…");
        Result pull = Sh(Compose + " exec -T ollama ollama pull " + model, 3 * 3600 * 1000, onLine);
        if (!pull.Ok) throw new AppError("モデルを取得できません");
    }

    public static string Tail(string text)
    {
        text = text.Trim();
        return text.Length > 300 ? text.Substring(text.Length - 300) : text;
    }
}
