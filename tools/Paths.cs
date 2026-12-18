using System;
using System.IO;
using System.Text.RegularExpressions;

// Portable copies have their own app folder. An installed release uses one
// small text pointer switched only after the new build passes its offline checks.
internal static class DeskPaths
{
    internal static string Resolve()
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        if (File.Exists(Path.Combine(root, "app", "support.py"))) return root;
        try
        {
            string slot = File.ReadAllText(Path.Combine(root, "current.txt")).Trim();
            if (!Regex.IsMatch(slot, @"\A[0-9]+\.[0-9]+\.[0-9]+(?:-rc\.[0-9]+)?-[a-f0-9]{12}\z"))
                return null;
            string folder = Path.Combine(root, "versions", slot);
            foreach (string dir in new [] {Path.Combine(root,"versions"), folder,
                Path.Combine(folder,"app"), Path.Combine(folder,"runtime")})
                if ((File.GetAttributes(dir) & FileAttributes.ReparsePoint) != 0) return null;
            return folder;
        }
        catch (IOException) { return null; }
        catch (UnauthorizedAccessException) { return null; }
    }
}
