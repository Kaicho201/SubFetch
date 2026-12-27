using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Windows.Forms;

namespace SubFetchLauncher
{
    internal static class Program
    {
        [STAThread]
        private static int Main(string[] args)
        {
            string baseDir = AppDomain.CurrentDomain.BaseDirectory;
            string pythonw = Path.Combine(baseDir, ".venv", "Scripts", "pythonw.exe");
            if (!File.Exists(pythonw))
            {
                return HandleMissingEnvironment(baseDir, pythonw);
            }

            var argBuilder = new StringBuilder("-m subfetch.gui");
            foreach (string arg in args)
            {
                argBuilder.Append(' ');
                argBuilder.Append(QuoteArg(arg));
            }

            var psi = new ProcessStartInfo
            {
                FileName = pythonw,
                Arguments = argBuilder.ToString(),
                WorkingDirectory = baseDir,
                UseShellExecute = false
            };

            try
            {
                using (Process proc = Process.Start(psi))
                {
                    if (proc == null)
                        return 1;
                    proc.WaitForExit();
                    return proc.ExitCode;
                }
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "Failed to start SubFetch:\n" + ex.Message +
                    "\n\nYou can run Repair-Dependencies.bat in:\n" + baseDir,
                    "SubFetch Launcher",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return 1;
            }
        }

        private static int HandleMissingEnvironment(string baseDir, string pythonw)
        {
            string repairBat = Path.Combine(baseDir, "Repair-Dependencies.bat");
            string guideTxt = Path.Combine(baseDir, "DEPENDENCIES_GUIDE.txt");

            string message =
                "SubFetch dependencies are not installed yet (missing:\n" + pythonw + ").\n\n" +
                "Choose an option:\n" +
                "  • Yes    = Run Repair-Dependencies now (downloads Python/packages if online)\n" +
                "  • No     = Open the manual Dependency Guide (winget / python.org / offline tips)\n" +
                "  • Cancel = Close";

            DialogResult choice = MessageBox.Show(
                message,
                "SubFetch — Dependencies Required",
                MessageBoxButtons.YesNoCancel,
                MessageBoxIcon.Warning
            );

            if (choice == DialogResult.Yes && File.Exists(repairBat))
            {
                Process.Start(new ProcessStartInfo
                {
                    FileName = repairBat,
                    WorkingDirectory = baseDir,
                    UseShellExecute = true
                });
            }
            else if (choice == DialogResult.No)
            {
                if (File.Exists(guideTxt))
                {
                    Process.Start(new ProcessStartInfo
                    {
                        FileName = "notepad.exe",
                        Arguments = QuoteArg(guideTxt),
                        UseShellExecute = true
                    });
                }
                else
                {
                    MessageBox.Show(
                        "Manual setup:\n" +
                        "1. Install Python 3.11+: winget install Python.Python.3.13\n" +
                        "   (or from https://www.python.org/downloads/windows/)\n" +
                        "2. Install FFmpeg (optional): winget install Gyan.FFmpeg.Essentials\n" +
                        "3. In " + baseDir + " run:\n" +
                        "   python -m venv .venv && .venv\\Scripts\\pip install .\\app",
                        "SubFetch Dependency Guide",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Information
                    );
                }
            }
            return 1;
        }

        private static string QuoteArg(string arg)
        {
            if (string.IsNullOrEmpty(arg))
                return "\"\"";
            if (arg.IndexOfAny(new[] { ' ', '\t', '"' }) < 0)
                return arg;
            return "\"" + arg.Replace("\"", "\\\"") + "\"";
        }
    }
}
