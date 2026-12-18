// Console entry point for the bundled CLI. Forward arguments without a shell.
using System;
using System.Diagnostics;
using System.IO;
using System.Text;

internal static class DeskCtl
{
    private static string Quote(string value)
    {
        var arg = new StringBuilder("\"");
        int count = 0;
        foreach (char c in value)
        {
            if (c == '\\') { count++; continue; }
            if (c == '"') arg.Append('\\', count + 1);
            arg.Append('\\', count);
            arg.Append(c);
            count = 0;
        }
        arg.Append('\\', count * 2);
        return arg.Append('"').ToString();
    }

    private static int Main(string[] args)
    {
        string root = DeskPaths.Resolve();
        if (root == null)
            return 1;
        string python = Path.Combine(root, "runtime", "python.exe");
        string script = Path.Combine(root, "app", "deskctl.py");
        var line = new StringBuilder("-I -B -X utf8 ");
        line.Append(Quote(script));
        foreach (string arg in args) line.Append(' ').Append(Quote(arg));
        var info = new ProcessStartInfo(python, line.ToString());
        info.UseShellExecute = false;
        try
        {
            using (var child = Process.Start(info))
            {
                child.WaitForExit();
                return child.ExitCode;
            }
        }
        catch (Exception)
        {
            Console.Error.WriteLine("Could not start deskctl. Check the extracted iPhone Desk folder.");
            return 1;
        }
    }
}
