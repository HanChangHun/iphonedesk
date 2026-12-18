// Thin Windows entry point. Keep the Qt app and its Python runtime side by side.
using System;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("iPhone Desk")]
[assembly: AssemblyProduct("iPhone Desk")]
[assembly: AssemblyDescription("Control your iPhone from Windows")]
[assembly: AssemblyVersion("VERSION_NUMBER")]
[assembly: AssemblyFileVersion("VERSION_NUMBER")]
[assembly: AssemblyInformationalVersion("VERSION_STRING")]

internal static class Launcher
{
    [STAThread]
    private static int Main(string[] args)
    {
        bool check = args.Length == 1 && args[0] == "--self-test";
        if (args.Length != 0 && !check)
            return 2;
        string root = DeskPaths.Resolve();
        if (root == null)
            return 1;
        string engine = Path.Combine(root, "runtime");
        string app = Path.Combine(root, "app");
        string script = Path.Combine(app, check ? "selfcheck.py" : "desk.py");
        string python = Path.Combine(engine, check ? "python.exe" : "pythonw.exe");
        try
        {
            foreach (string file in new [] {python, script, Path.Combine(engine, "python313.dll"),
                Path.Combine(engine, "python313._pth"), Path.Combine(app, "requirements.lock")})
            {
                if (!File.Exists(file))
                    throw new FileNotFoundException();
            }
            var start = new ProcessStartInfo(python, "-I -B -X utf8 \"" + script + "\"");
            start.WorkingDirectory = app;
            start.UseShellExecute = false;
            start.CreateNoWindow = true;
            foreach (string name in new [] {"PYTHONHOME", "PYTHONPATH", "QT_PLUGIN_PATH",
                "QML2_IMPORT_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH", "QT_QPA_PLATFORM"})
                start.EnvironmentVariables.Remove(name);
            using (var child = Process.Start(start))
            {
                child.WaitForExit();
                if (check || child.ExitCode == 0)
                    return child.ExitCode;
            }
        }
        catch (Exception)
        {
            if (check)
                return 1;
        }
        MessageBox.Show(
            CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "ko"
                ? "iPhone Desk를 시작할 수 없습니다. 설치 파일을 다시 실행하거나 포터블 폴더에서 Check.cmd를 실행하세요."
                : "Could not start iPhone Desk. Run setup again or use Check.cmd in the portable folder.",
            "iPhone Desk", MessageBoxButtons.OK, MessageBoxIcon.Warning);
        return 1;
    }
}
