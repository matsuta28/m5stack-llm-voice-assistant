// タスクトレイのアイコンとメニュー。
//
// アイコンの色: 緑 = 動作中、灰 = 停止中、黄 = 切り替え中か一部だけ動作中。
// 起動したときは、最後に選んだ状態が「開始」だったときだけサーバーを始める。
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Threading;
using System.Windows.Forms;

class Tray : ApplicationContext
{
    const string Title = "音声アシスタントのサーバー";

    readonly NotifyIcon icon = new NotifyIcon();
    readonly Form host = new Form();   // 別スレッドから画面のスレッドへ戻るための、見えない窓
    readonly Dictionary<State, Icon> pictures = new Dictionary<State, Icon>();
    readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer();
    readonly ToolStripMenuItem statusItem = new ToolStripMenuItem("確認中");
    readonly ToolStripMenuItem startItem = new ToolStripMenuItem("開始");
    readonly ToolStripMenuItem stopItem = new ToolStripMenuItem("停止(GPU を空ける)");
    readonly ToolStripMenuItem fullItem = new ToolStripMenuItem("完全に停止(WSL も止める)");
    readonly ToolStripMenuItem autoItem = new ToolStripMenuItem("ログオン時に起動する");
    State state = State.Busy;
    bool busy;
    bool checking;
    SetupForm setup;

    public Tray()
    {
        IntPtr handle = host.Handle;   // 窓を作らせる(表示はしない)
        ContextMenuStrip menu = new ContextMenuStrip();
        statusItem.Enabled = false;
        startItem.Click += delegate { Switch(delegate { Wsl.Start(); }); };
        stopItem.Click += delegate { Switch(delegate { Wsl.Stop(false); }); };
        fullItem.Click += delegate { Switch(delegate { Wsl.Stop(true); }); };
        autoItem.Click += delegate { Settings.Autostart = !Settings.Autostart; };
        menu.Items.Add(statusItem);
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add(startItem);
        menu.Items.Add(stopItem);
        menu.Items.Add(fullItem);
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add("セットアップ…", null, delegate { ShowSetup(); });
        menu.Items.Add(autoItem);
        menu.Items.Add("登録を消して終了…", null, delegate { Unregister(); });
        menu.Items.Add("終了(サーバーの状態は変えない)", null, delegate { Quit(); });
        menu.Opening += delegate { autoItem.Checked = Settings.Autostart; };

        icon.ContextMenuStrip = menu;
        Show(State.Busy, "確認中");
        icon.Visible = true;

        timer.Interval = 5000;
        timer.Tick += delegate { Refresh(); };
        timer.Start();

        // exe を別の場所へ移しても、ログオン時の起動が新しい場所を指すようにする
        if (Settings.Autostart) Settings.Autostart = true;

        if (!Settings.SetupDone)
            ShowSetup();
        else if (Settings.Wanted == "on")
            Switch(delegate { Wsl.Start(); });   // 前回「開始」のままだったら、始め直す
        else
            Refresh();
    }

    // --- 表示 -----------------------------------------------------------

    void Show(State now, string text)
    {
        state = now;
        statusItem.Text = text;
        icon.Icon = Picture(now);
        string tip = "サーバー: " + text;
        icon.Text = tip.Length > 63 ? tip.Substring(0, 63) : tip;   // 上限は 63 文字
        startItem.Enabled = !busy && now != State.On;
        stopItem.Enabled = !busy && (now == State.On || now == State.Partial);
        fullItem.Enabled = !busy && now != State.OffFull;
    }

    Icon Picture(State now)
    {
        if (pictures.ContainsKey(now)) return pictures[now];
        Color body = Color.FromArgb(225, 170, 30), bean = Color.FromArgb(250, 220, 120);
        if (now == State.On) { body = Color.FromArgb(126, 190, 60); bean = Color.FromArgb(200, 235, 140); }
        if (now == State.Off) { body = Color.FromArgb(120, 120, 120); bean = Color.FromArgb(175, 175, 175); }
        if (now == State.OffFull) { body = Color.FromArgb(80, 80, 80); bean = Color.FromArgb(130, 130, 130); }
        // 枝豆のさやを模した絵(豆 3 つ)
        using (Bitmap bitmap = new Bitmap(32, 32))
        using (Graphics g = Graphics.FromImage(bitmap))
        using (GraphicsPath pod = new GraphicsPath())
        {
            g.SmoothingMode = SmoothingMode.AntiAlias;
            pod.AddArc(1, 8, 16, 16, 90, 180);
            pod.AddArc(15, 8, 16, 16, 270, 180);
            pod.CloseFigure();
            using (Brush fill = new SolidBrush(body)) g.FillPath(fill, pod);
            using (Pen edge = new Pen(Color.FromArgb(40, 60, 20), 1.5f)) g.DrawPath(edge, pod);
            using (Brush fill = new SolidBrush(bean))
                foreach (int x in new int[] { 5, 12, 19 }) g.FillEllipse(fill, x, 12, 8, 8);
            pictures[now] = Icon.FromHandle(bitmap.GetHicon());
        }
        return pictures[now];
    }

    static string Describe(State now, int running, int total)
    {
        string text = "切り替え中…";
        if (now == State.On) text = "動作中";
        if (now == State.Off) text = "停止中(GPU は空き)";
        if (now == State.OffFull) text = "停止中(WSL も停止)";
        if (now == State.Partial) text = "一部だけ動作中(" + running + "/" + total + ")";
        string gpu = Wsl.GpuMemory();
        return gpu == "" ? text : text + " GPU " + gpu;
    }

    // --- 別スレッドでの確認と切り替え ----------------------------------

    void OnUi(MethodInvoker action)
    {
        try { host.BeginInvoke(action); } catch (InvalidOperationException) { }
    }

    public void Refresh()
    {
        if (busy || checking) return;
        checking = true;
        ThreadPool.QueueUserWorkItem(delegate
        {
            State now = State.Busy;
            string text;
            try
            {
                int running, total;
                now = Wsl.Status(out running, out total);
                text = Describe(now, running, total);
            }
            catch (Exception e) { text = "状態が分かりません: " + e.Message; }
            OnUi(delegate
            {
                checking = false;
                if (!busy) Show(now, text);
            });
        });
    }

    void Switch(MethodInvoker action)
    {
        if (busy) return;
        busy = true;
        Show(State.Busy, "切り替え中…");
        ThreadPool.QueueUserWorkItem(delegate
        {
            string error = null;
            try { action(); }
            catch (Exception e) { error = e.Message; }
            OnUi(delegate
            {
                busy = false;
                if (error != null)
                    icon.ShowBalloonTip(10000, "サーバーを切り替えられません", error, ToolTipIcon.Error);
                Refresh();
            });
        });
    }

    // セットアップの間は、定期的な確認と切り替えを止める。
    // どのスレッドから呼んでもよい。
    public void SetBusy(bool value)
    {
        OnUi(delegate
        {
            busy = value;
            if (value) Show(State.Busy, "セットアップ中…");
            else Refresh();
        });
    }

    // --- メニュー -------------------------------------------------------

    void ShowSetup()
    {
        if (setup == null || setup.IsDisposed) setup = new SetupForm(this);
        setup.Show();
        setup.Activate();
    }

    void Unregister()
    {
        DialogResult answer = MessageBox.Show(
            "このアプリが Windows に書いたもの(ログオン時の起動と、覚えている設定)を消して終了します。\n\n"
            + "サーバーの状態は変えません。止めたいときは、先に「完全に停止」を選んでください。\n"
            + "WSL の中のコンテナと、ファイアウォールの規則は残ります(消し方は手順書にあります)。\n\n"
            + "消してよいですか?", Title, MessageBoxButtons.YesNo, MessageBoxIcon.Question);
        if (answer != DialogResult.Yes) return;
        Settings.RemoveAll();
        Quit();
    }

    void Quit()
    {
        icon.Visible = false;
        ExitThread();
    }
}

static class Program
{
    [STAThread]
    static void Main()
    {
        bool first;
        using (Mutex mutex = new Mutex(true, "VoiceAssistantServerTray", out first))
        {
            if (!first) return;   // 二重に起動しない
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new Tray());
        }
    }
}
