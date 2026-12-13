namespace Intelliman.AppHost;

internal sealed record AppHostOptions(
    string Environment = "LOCAL",
    string? ExportDirectory = null,
    string? Prefix = null,
    string? Location = null,
    bool IncludePreprocessor = false,
    bool ShowHelp = false)
{
    public bool IsExport => this.ExportDirectory is not null;

    public static AppHostOptions Parse(string[] arguments)
    {
        string? environment = null;
        string? exportDirectory = null;
        string? prefix = null;
        string? location = null;
        bool includePreprocessor = false;

        if (arguments is ["--help"])
        {
            return new(ShowHelp: true);
        }

        HashSet<string> suppliedOptions = new(StringComparer.Ordinal);
        for (int index = 0; index < arguments.Length; index++)
        {
            string option = arguments[index];
            bool isNewOption = suppliedOptions.Add(option);
            if (!isNewOption)
            {
                throw new ArgumentException($"Option '{option}' was supplied more than once.");
            }

            switch (option)
            {
                case "--export-azure-model":
                    exportDirectory = ReadValue(arguments, ref index);
                    break;
                case "--environment":
                    environment = ReadValue(arguments, ref index);
                    break;
                case "--prefix":
                    prefix = ReadValue(arguments, ref index);
                    break;
                case "--location":
                    location = ReadValue(arguments, ref index);
                    break;
                case "--include-preprocessor":
                    includePreprocessor = true;
                    break;
                default:
                    throw new ArgumentException($"Unknown option '{option}'. Use --help for supported commands.");
            }
        }

        if (exportDirectory is null)
        {
            if (prefix is not null || location is not null || environment is not null and not "LOCAL")
            {
                throw new ArgumentException("Local startup uses LOCAL and does not accept Azure resource inputs. Use --export-azure-model for TEST or PROD resource definitions.");
            }

            return new(IncludePreprocessor: includePreprocessor);
        }

        if (environment is not ("TEST" or "PROD"))
        {
            throw new ArgumentException("Azure model export requires --environment TEST or --environment PROD.");
        }

        if (prefix is null || prefix.Length is < 3 or > 15 || prefix[0] is < 'a' or > 'z'
            || prefix.Any(character => character is not (>= 'a' and <= 'z') and not (>= '0' and <= '9')))
        {
            throw new ArgumentException("Azure model export requires --prefix with 3–15 lowercase letters or digits, starting with a letter.");
        }

        if (location is null || location.Length == 0 || location[0] is < 'a' or > 'z'
            || location.Any(character => character is not (>= 'a' and <= 'z') and not (>= '0' and <= '9')))
        {
            throw new ArgumentException("Azure model export requires --location with a lowercase Azure region code, such as westus2.");
        }

        return new(environment, Path.GetFullPath(exportDirectory), prefix, location, includePreprocessor);
    }

    private static string ReadValue(string[] arguments, ref int index)
    {
        string option = arguments[index];
        index++;
        if (index == arguments.Length || string.IsNullOrWhiteSpace(arguments[index])
            || arguments[index].StartsWith("--", StringComparison.Ordinal))
        {
            throw new ArgumentException($"Option '{option}' requires a value.");
        }

        return arguments[index];
    }
}