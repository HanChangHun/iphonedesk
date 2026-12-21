// The setup program installs only for the current Windows user. No service or elevation.
using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("iPhoneDesk Setup")]
[assembly: AssemblyProduct("iPhoneDesk")]
[assembly: AssemblyVersion("VERSION_NUMBER")]
[assembly: AssemblyInformationalVersion("VERSION_STRING")]
[assembly: DefaultDllImportSearchPaths(DllImportSearchPath.System32)]

internal sealed class Setup : Form
{
    const string Version = "VERSION_STRING";
    const string Digest = "ARCHIVE_SHA256";
    static readonly string Home = InstallFolder(Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs"));
    static string Launcher { get { return InstalledLauncher(Home); } }

    // Keep existing version pointers and deskctl registrations in their original folder.
    static string InstallFolder(string programs)
    {
        string current = Path.Combine(programs, "iPhoneDesk");
        string legacy = Path.Combine(programs, "iPhone Desk");
        return !File.Exists(Path.Combine(current, "current.txt")) &&
            File.Exists(Path.Combine(legacy, "current.txt")) ? legacy : current;
    }

    static string InstalledLauncher(string home)
    {
        string current = Path.Combine(home, "iPhoneDesk.exe");
        // An update started by 1.x still has the original launcher until activation.
        return !File.Exists(current) && Path.GetFileName(home) == "iPhone Desk"
            ? Path.Combine(home, "iPhone Desk.exe") : current;
    }

    static readonly bool Korean = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "ko";
    static string T(string ko, string en) {return Korean ? ko : en;}

    [DllImport("user32.dll")]
    static extern bool SetProcessDPIAware();
    [DllImport("dwmapi.dll")]
    static extern int DwmSetWindowAttribute(IntPtr hwnd,int attribute,ref int value,int size);
    protected override void OnHandleCreated(EventArgs args)
    {
        base.OnHandleCreated(args);
        int value=1;
        DwmSetWindowAttribute(Handle,20,ref value,4);
    }

    static Stream Payload()
    {
        Stream file = Assembly.GetExecutingAssembly().GetManifestResourceStream("bundle.zip");
        using (SHA256 sha = SHA256.Create())
        {
            string hash = BitConverter.ToString(sha.ComputeHash(file)).Replace("-", "").ToLowerInvariant();
            if (hash != Digest) throw new InvalidDataException();
        }
        file.Position = 0;
        return file;
    }

    static bool Existing(string name)
    {
        Mutex mutex;
        if (!Mutex.TryOpenExisting(@"Local\"+name, out mutex)) return false;
        mutex.Dispose();
        return true;
    }

    static bool Installed()
    {
        // bootstrap.py validates the active version pointer again under the setup mutex.
        string marker = Path.Combine(Home,"current.txt");
        string versions = Path.Combine(Home,"versions");
        try {
            if (!File.Exists(Launcher) || !File.Exists(marker) || !Directory.Exists(versions)) return false;
            foreach (string path in new [] {Home,versions,marker,Launcher})
                if ((File.GetAttributes(path) & FileAttributes.ReparsePoint)!=0) return false;
            return true;
        } catch (IOException) { return false; }
          catch (UnauthorizedAccessException) { return false; }
    }

    static void Install(Action<int> progress, bool update)
    {
        bool first;
        using (var mutex = new Mutex(false, @"Local\HanChangHun.iPhoneDesk.Setup", out first))
        {
            if (!first) throw new InvalidOperationException("busy");
            if (update)
            {
                if (!File.Exists(Path.Combine(Home, "current.txt"))) throw new InvalidOperationException();
                // Never close the GUI or disconnect an active iPhone. The old app
                // may be finishing shutdown, and a new launch can defer this update.
                for (int i=0;i<50 && Existing("iPhoneDeskLocalUsbWindow");i++) Thread.Sleep(200);
                if (Existing("iPhoneDeskLocalUsbWindow")) throw new InvalidOperationException("busy");
            }
            progress(3);
            string folder = Path.Combine(Home, "versions", Version+"-"+Guid.NewGuid().ToString("N").Substring(0,12));
            if (Directory.Exists(folder)) throw new IOException();
            foreach (string parent in new [] {Home, Path.Combine(Home,"versions")})
                if (Directory.Exists(parent) && (File.GetAttributes(parent) & FileAttributes.ReparsePoint)!=0)
                    throw new IOException();
            try
            {
                using (Stream bytes = Payload())
                using (var archive = new ZipArchive(bytes, ZipArchiveMode.Read))
                {
                    foreach (ZipArchiveEntry entry in archive.Entries)
                    {
                        string path = Path.GetFullPath(Path.Combine(folder,entry.FullName));
                        if (entry.FullName.Contains(":") || !path.StartsWith(folder+"\\",StringComparison.OrdinalIgnoreCase))
                            throw new InvalidDataException();
                        Directory.CreateDirectory(Path.GetDirectoryName(path));
                        using (Stream source = entry.Open())
                        using (Stream dest = new FileStream(path,FileMode.CreateNew,FileAccess.Write,FileShare.None))
                            source.CopyTo(dest);
                    }
                }
                progress(8);
                string py = Path.Combine(folder,"runtime","python.exe");
                string script = Path.Combine(folder,"app","bootstrap.py");
                var info=new ProcessStartInfo(py, "-I -B -X utf8 \""+script+"\"");
                info.UseShellExecute=false;
                info.CreateNoWindow=true;
                info.RedirectStandardOutput=true;
                info.WorkingDirectory=folder;
                foreach (string name in new [] {"PYTHONHOME","PYTHONPATH","QT_PLUGIN_PATH",
                    "QML2_IMPORT_PATH","QT_QPA_PLATFORM_PLUGIN_PATH","QT_QPA_PLATFORM"})
                    info.EnvironmentVariables.Remove(name);
                using (var child=Process.Start(info))
                {
                    string line;
                    while ((line=child.StandardOutput.ReadLine())!=null)
                    {
                        int value;
                        if (int.TryParse(line,out value) && value>0 && value<=100) progress(value);
                    }
                    child.WaitForExit();
                    if (child.ExitCode!=0) throw new IOException();
                }
            }
            catch
            {
                // A failed attempt owns only its fresh, random directory. Never remove
                // an active version, a linked folder or a path supplied by a caller.
                try {
                    string marker=Path.Combine(Home,"current.txt");
                    string slot=Path.GetFileName(folder);
                    if ((!File.Exists(marker) || File.ReadAllText(marker).Trim()!=slot)
                        && Directory.Exists(folder) && OrdinaryTree(folder))
                        Directory.Delete(folder,true);
                } catch (IOException) {} catch (UnauthorizedAccessException) {}
                throw;
            }
        }
    }

    static bool OrdinaryTree(string root)
    {
        if ((File.GetAttributes(root) & FileAttributes.ReparsePoint)!=0) return false;
        foreach(string dir in Directory.EnumerateDirectories(root))
            if (!OrdinaryTree(dir)) return false;
        return true;
    }

    readonly Label title = new Label();
    readonly Label body = new Label();
    readonly Label detail = new Label();
    readonly Panel track = new Panel();
    readonly Panel fill = new Panel();
    readonly Button action = new Button();
    readonly Button reopen = new Button();
    readonly BackgroundWorker worker = new BackgroundWorker();
    bool complete;
    static Color Ink = Color.FromArgb(245,241,253);
    static Color Soft = Color.FromArgb(198,188,216);
    static Color Accent = Color.FromArgb(127,66,220);
    void TextBlock(Label label, int x, int y, int width, int height, float size, Color color, string text, bool bold)
    {
        label.SetBounds(x,y,width,height);
        label.Font=new Font(Korean?"Malgun Gothic":"Segoe UI",size,bold?FontStyle.Bold:FontStyle.Regular,GraphicsUnit.Pixel);
        label.ForeColor=color;
        label.Text=text;
        Controls.Add(label);
    }
    void ShowProgress(int value)
    {
        fill.Width=Math.Max(1,track.ClientSize.Width*value/100);
        detail.Text=(value<10 ? T("설치 준비 중","Preparing installation") :
            value<69 ? T("필요한 파일 확인 중","Checking required files") :
            value<90 ? T("파일 준비 중","Preparing files") :
            T("시작 검사 중","Running startup checks"))+"    "+value+"%";
    }
    void OpenApp()
    {
        try {
            if (Installed()) {
                var start = new ProcessStartInfo(Launcher) { WorkingDirectory=Home, UseShellExecute=false };
                using (var child=Process.Start(start)) {
                    if (child!=null) {
                        Close();
                        return;
                    }
                }
            }
        } catch (Win32Exception) {}
          catch (InvalidOperationException) {}
        body.Text=T("iPhoneDesk를 열 수 없습니다. 시작 메뉴에서 다시 열어 보세요.",
            "Could not open iPhoneDesk. Try opening it from the Start menu.");
        detail.Text=T("문제가 계속되면 설치 파일을 다시 실행하세요.",
            "If this continues, run the installer again.");
    }
    Setup(bool restart)
    {
        AutoScaleMode=AutoScaleMode.None;
        ClientSize=new Size(494,318);
        FormBorderStyle=FormBorderStyle.FixedSingle;
        MaximizeBox=false;
        BackColor=Color.FromArgb(26,22,36);
        StartPosition=FormStartPosition.CenterScreen;
        Text="iPhoneDesk";
        var resources=Assembly.GetExecutingAssembly();
        Icon=new Icon(resources.GetManifestResourceStream("iPhoneDesk.ico"));
        var logo = new PictureBox();
        logo.SetBounds(30,28,48,48);
        logo.SizeMode=PictureBoxSizeMode.Zoom;
        using (var icon=new Icon(resources.GetManifestResourceStream("iPhoneDesk.ico"),128,128))
            logo.Image=icon.ToBitmap();
        Controls.Add(logo);
        TextBlock(title,92,25,370,36,23,Ink,"iPhoneDesk",true);
        TextBlock(new Label(),94,59,365,28,13,Soft,"Windows x64   /   "+Version,false);
        TextBlock(body,30,102,438,77,15,Ink,
            T("현재 계정에만 설치합니다. PyPI에서 약 154 MiB를 받습니다.\r\niPhone은 앱에서 직접 연결하세요.",
            "Installs for this account only. Downloads about 154 MiB from PyPI.\r\nConnect your iPhone in the app."),false);
        track.SetBounds(32,193,430,5);
        track.BackColor=Color.FromArgb(61,53,80);
        fill.SetBounds(0,0,0,5);
        fill.BackColor=Color.FromArgb(190,149,251);
        track.Controls.Add(fill);
        Controls.Add(track);
        TextBlock(detail,30,211,437,35,13,Soft,
            T("업데이트가 준비되면 앱에서 ‘설치 및 다시 시작’을 누르세요.",
              "When an update is ready, select “Install & restart” in the app."),false);
        detail.UseMnemonic=false;
        action.Text=T("설치","Install");
        action.SetBounds(312,250,150,42);
        action.Font=new Font(Korean?"Malgun Gothic":"Segoe UI",15,FontStyle.Bold,GraphicsUnit.Pixel);
        action.ForeColor=Color.White;
        action.BackColor=Accent;
        action.FlatStyle=FlatStyle.Flat;
        action.FlatAppearance.BorderSize=0;
        action.Cursor=Cursors.Hand;
        Controls.Add(action);
        reopen.Text=T("기존 앱 열기","Open current app");
        reopen.SetBounds(130,250,170,42);
        reopen.Font=action.Font;
        reopen.ForeColor=Ink;
        reopen.FlatStyle=FlatStyle.Flat;
        reopen.FlatAppearance.BorderColor=Soft;
        reopen.Cursor=Cursors.Hand;
        reopen.Visible=false;
        reopen.Click+=delegate { OpenApp(); };
        Controls.Add(reopen);
        AcceptButton=action;
        using (Graphics screen=CreateGraphics()) {
            float scale=screen.DpiX/96f;
            if(Math.Abs(scale-1f)>.01f) {
                Scale(new SizeF(scale,scale));
                foreach(Control c in Controls)
                    if(c is Label || c is Button)
                        c.Font=new Font(c.Font.FontFamily,c.Font.Size*scale,c.Font.Style,GraphicsUnit.Pixel);
            }
        }
        worker.WorkerReportsProgress=true;
        worker.DoWork+=delegate { Install(delegate(int v){worker.ReportProgress(v);},restart); };
        worker.ProgressChanged+=delegate(object sender,ProgressChangedEventArgs e){ ShowProgress(e.ProgressPercentage); };
        worker.RunWorkerCompleted+=delegate(object sender,RunWorkerCompletedEventArgs e)
        {
            action.Enabled=true;
            if(e.Error!=null){
                body.Text=e.Error.Message=="busy"
                    ? T("iPhoneDesk 또는 다른 설치 프로그램이 실행 중입니다. 종료한 뒤 다시 시도하세요.",
                        "Close iPhoneDesk or wait for the other installation to finish, then retry.")
                    : T("설치에 실패했습니다. 인터넷 연결과 남은 공간을 확인하세요.",
                        "Setup failed. Check your internet connection and free space.");
                detail.Text=T("연결 설정은 유지됩니다.","Your connection settings are unchanged.");
                action.Text=T("다시 시도","Retry");
                reopen.Visible=restart && Installed();
                return;
            }
            complete=true;
            body.Text=T("설치가 끝났습니다. 시작 메뉴에서도 앱을 열 수 있습니다.",
                "Setup complete. You can also open iPhoneDesk from Start.");
            detail.Text=T("앱에서 무선 등록을 선택하거나 USB로 연결하세요.",
                "Choose Wi-Fi setup in the app or connect by USB.");
            action.Text=T("앱 열기","Open app");
            if(restart) OpenApp();
        };
        action.Click+=delegate
        {
            if(complete){
                OpenApp();
                return;
            }
            reopen.Visible=false;
            action.Enabled=false;
            action.Text=T("설치 중…","Installing…");
            fill.Width=0;
            detail.Text=restart ? T("앱이 종료되기를 기다리는 중","Waiting for iPhoneDesk to close…") : "";
            body.Text=restart
                ? T("iPhoneDesk를 업데이트하고 있습니다. 설치가 끝나면 앱이 다시 열립니다.",
                    "Updating iPhoneDesk. The app will reopen when the update is complete.")
                : T("설치 파일을 검사하고 있습니다. 잠시만 기다려 주세요.",
                    "Checking files. Keep this window open until setup finishes.");
            worker.RunWorkerAsync();
        };
        if(restart) Shown+=delegate { action.PerformClick(); };
        FormClosing+=delegate(object sender,FormClosingEventArgs e){
            if(worker.IsBusy && e.CloseReason==CloseReason.UserClosing)e.Cancel=true;
        };
    }
    [STAThread]
    static int Main(string[] args)
    {
        try {
            if(args.Length==1 && args[0]=="--self-test"){
                var search=Assembly.GetExecutingAssembly().GetCustomAttribute<DefaultDllImportSearchPathsAttribute>();
                if(search==null || search.Paths!=DllImportSearchPath.System32)return 1;
                using(Stream data=Payload())
                using(var archive=new ZipArchive(data,ZipArchiveMode.Read))
                    return archive.GetEntry("app/desk.py")!=null && archive.GetEntry("runtime/python.exe")!=null ? 0 : 1;
            }
            if(args.Length==1 && args[0]=="--update"){
                Install(delegate(int progress){},true);
                return 0;
            }
            bool restart=args.Length==1 && args[0]=="--update-restart";
            if(args.Length!=0 && !restart)return 2;
            SetProcessDPIAware();
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            if(restart && !Installed()){
                MessageBox.Show(T("설치된 iPhoneDesk를 찾을 수 없습니다. 설치 파일을 다시 실행하세요.",
                    "Could not find an installed copy of iPhoneDesk. Please run setup again."),
                    "iPhoneDesk",MessageBoxButtons.OK,MessageBoxIcon.Warning);
                return 1;
            }
            Application.Run(new Setup(restart));
            return 0;
        }catch(Exception){return 1;}
    }
}
