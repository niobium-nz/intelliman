namespace Intelliman.AppHost;

internal sealed record AppHostOptions(
    string Environment = "LOCAL",
    string? ExportDirectory = null,
    string? Prefix = null,
    string? Location = null,
    bool IncludePreprocessor = false,
    bool IncludeTestHosting = false,
    bool IncludeTestFiles = false,
    bool IncludeTestSender = false,
    bool IncludeDirectState = false,
    bool IncludeDirectWorker = false,
    bool IncludeEdgeIdentities = false,
    bool IncludeDirectAccess = false,
    bool IncludeEdgeFederation = false,
    bool IncludeProdHosting = false,
    bool IncludeProdStandby = false,
    bool IncludeProdPairing = false,
    bool IncludeTestIssuer = false,
    bool ShowHelp = false,
    bool IncludeHostingFoundation = false,
    bool IncludeOnboardingCatalog = false,
    bool IncludeEdgeIssuer = false,
    bool IncludeNoticeControlState = false,
    bool IncludeRecoveryState = false,
    bool IncludePreprocessorHost = false,
    bool IncludeEdgeTrust = false)
{
    public bool IsExport => this.ExportDirectory is not null;

    public static AppHostOptions Parse(string[] arguments)
    {
        string? environment = null;
        string? exportDirectory = null;
        string? prefix = null;
        string? location = null;
        bool includePreprocessor = false;
        bool includeTestHosting = false;
        bool includeTestFiles = false;
        bool includeTestSender = false;
        bool includeDirectState = false;
        bool includeDirectWorker = false;
        bool includeEdgeIdentities = false;
        bool includeDirectAccess = false;
        bool includeEdgeFederation = false;
        bool includeProdHosting = false;
        bool includeProdStandby = false;
        bool includeProdPairing = false;
        bool includeTestIssuer = false;
        bool includeHostingFoundation = false;
        bool includeOnboardingCatalog = false;
        bool includeEdgeIssuer = false;
        bool includeEdgeTrust = false;
        bool includeNoticeControlState = false;
        bool includeRecoveryState = false;
        bool includePreprocessorHost = false;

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
                case "--include-preprocessor-host":
                    includePreprocessorHost = true;
                    break;
                case "--include-prod-hosting":
                    includeProdHosting = true;
                    break;
                case "--include-recovery-state":
                    includeRecoveryState = true;
                    break;
                case "--include-notice-control-state":
                    includeNoticeControlState = true;
                    break;
                case "--include-onboarding-catalog":
                    includeOnboardingCatalog = true;
                    break;
                case "--include-hosting-foundation":
                    includeHostingFoundation = true;
                    break;
                case "--include-test-hosting":
                    includeTestHosting = true;
                    break;
                case "--include-test-files":
                    includeTestFiles = true;
                    break;
                case "--include-direct-state":
                    includeDirectState = true;
                    break;
                case "--include-test-sender":
                    includeTestSender = true;
                    break;
                case "--include-direct-access":
                    includeDirectAccess = true;
                    break;
                case "--include-edge-issuer":
                    includeEdgeIssuer = true;
                    break;
                case "--include-edge-trust":
                    includeEdgeTrust = true;
                    break;
                case "--include-test-issuer":
                    includeTestIssuer = true;
                    break;
                case "--include-edge-federation":
                    includeEdgeFederation = true;
                    break;
                case "--include-edge-identities":
                    includeEdgeIdentities = true;
                    break;
                case "--include-prod-pairing":
                    includeProdPairing = true;
                    includeDirectWorker = true;
                    break;
                case "--include-prod-standby":
                    includeProdStandby = true;
                    includeDirectWorker = true;
                    break;
                case "--include-direct-worker":
                    includeDirectWorker = true;
                    break;
                default:
                    throw new ArgumentException($"Unknown option '{option}'. Use --help for supported commands.");
            }
        }

        if (includePreprocessorHost && (exportDirectory is null || suppliedOptions.Count != 5))
        {
            throw new ArgumentException("Use --include-preprocessor-host alone in an empty Azure model export with explicit environment, prefix and location.");
        }

        if (includeRecoveryState && (exportDirectory is null || suppliedOptions.Count != 5))
        {
            throw new ArgumentException("Use --include-recovery-state alone in an empty Azure model export with explicit environment, prefix and location.");
        }

        if (includeNoticeControlState && (exportDirectory is null || suppliedOptions.Count != 5))
        {
            throw new ArgumentException("Use --include-notice-control-state alone in an empty Azure model export with explicit environment, prefix and location.");
        }

        if (includeEdgeIssuer && (exportDirectory is null || suppliedOptions.Count != 5))
        {
            throw new ArgumentException("Use --include-edge-issuer alone in an empty Azure model export with explicit environment, prefix and location.");
        }

        if (includeEdgeTrust && (exportDirectory is null || suppliedOptions.Count != 5))
        {
            throw new ArgumentException("Use --include-edge-trust alone in an empty Azure model export with explicit environment, prefix and location.");
        }

        if (includeOnboardingCatalog && (exportDirectory is null || suppliedOptions.Count != 5))
        {
            throw new ArgumentException("Use --include-onboarding-catalog alone in an empty Azure model export with explicit environment, prefix and location.");
        }

        if (includeHostingFoundation && (exportDirectory is null || suppliedOptions.Count != 5))
        {
            throw new ArgumentException("Use --include-hosting-foundation alone in an empty Azure model export with explicit environment, prefix and location.");
        }

        if ((includeProdStandby || includeProdPairing) && (environment != "PROD" || suppliedOptions.Count != 5))
        {
            throw new ArgumentException("Use --include-prod-standby or --include-prod-pairing alone for a dedicated intelliman PROD export in westus2.");
        }

        if (includeTestIssuer && (exportDirectory is null || environment != "TEST" || prefix != "intelliman"
            || location != "westus2" || suppliedOptions.Count != 5))
        {
            throw new ArgumentException("Use --include-test-issuer alone for a dedicated intelliman TEST export in westus2.");
        }

        if (includeEdgeFederation && (exportDirectory is null || environment != "TEST" || prefix != "intelliman"
            || location != "westus2" || suppliedOptions.Count != 5))
        {
            throw new ArgumentException("Use --include-edge-federation alone for a dedicated intelliman TEST export in westus2.");
        }

        if (includeProdHosting && (exportDirectory is null || environment != "PROD" || prefix != "intelliman"
            || location != "westus2" || includeEdgeIdentities || includeDirectAccess || includeDirectState
            || includeDirectWorker || includePreprocessor || includeTestHosting || includeTestFiles || includeTestSender))
        {
            throw new ArgumentException("Use --include-prod-hosting alone for a dedicated intelliman PROD export in westus2.");
        }

        if ((includeEdgeIdentities || includeDirectAccess) && (exportDirectory is null
            || (includeEdgeIdentities && includeDirectAccess) || includeDirectState || includeDirectWorker
            || includePreprocessor || includeTestHosting || includeTestFiles || includeTestSender
            || prefix != "intelliman" || location != "westus2"))
        {
            throw new ArgumentException("Use --include-edge-identities or --include-direct-access alone for a dedicated intelliman export in westus2.");
        }

        if (includeDirectWorker && (exportDirectory is null || includeDirectState || includePreprocessor || includeTestHosting
            || includeTestFiles || includeTestSender || prefix != "intelliman" || location != "westus2"))
        {
            throw new ArgumentException("Use --include-direct-worker alone for a dedicated intelliman export in westus2.");
        }

        if (includeTestHosting && (exportDirectory is null || environment != "TEST" || !includePreprocessor
            || prefix != "intelliman" || location != "westus2"))
        {
            throw new ArgumentException("--include-test-hosting requires an Azure export with --environment TEST --include-preprocessor --prefix intelliman --location westus2.");
        }

        if (includeTestFiles && (exportDirectory is null || environment != "TEST" || includeTestHosting
            || prefix != "intelliman" || location != "westus2"))
        {
            throw new ArgumentException("--include-test-files requires a separate intelliman TEST export in westus2.");
        }

        if (includeTestSender && (exportDirectory is null || environment != "TEST" || includeTestHosting || includeTestFiles
            || includePreprocessor || prefix != "intelliman" || location != "westus2"))
        {
            throw new ArgumentException("--include-test-sender requires a separate intelliman TEST export in westus2.");
        }

        if (includeDirectState && (exportDirectory is null || prefix != "intelliman" || location != "westus2"
            || includePreprocessor || includeTestHosting || includeTestFiles || includeTestSender))
        {
            throw new ArgumentException("--include-direct-state requires a separate intelliman TEST or PROD export in westus2.");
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

        string destination = Path.GetFullPath(exportDirectory);
        if (includeDirectWorker || includeDirectState || includeEdgeIdentities || includeDirectAccess || includeEdgeFederation || includeProdHosting || includeTestIssuer
            || includeHostingFoundation || includeOnboardingCatalog || includeEdgeIssuer || includeNoticeControlState || includeRecoveryState
            || includePreprocessorHost || includeEdgeTrust)
        {
            if (Directory.Exists(destination) && Directory.EnumerateFileSystemEntries(destination).Any())
            {
                throw new ArgumentException("Use a new empty directory for each Direct export.");
            }
        }
        else if (new[] { "intelliman-direct.bicep", "intelliman-direct.json", "direct-guard.cjs",
            "intelliman-state.bicep", "intelliman-state.json", "intelliman-edge-identities.bicep",
            "intelliman-edge-identities.json", "intelliman-direct-access.bicep", "intelliman-direct-access.json",
            "intelliman-edge-federation.bicep", "intelliman-edge-federation.json",
            "intelliman-test-issuer.bicep", "intelliman-test-issuer.json",
            "intelliman-edge-issuer.bicep", "intelliman-edge-issuer.json",
            "intelliman-edge-trust.bicep", "intelliman-edge-trust.json",
            "intelliman-prod-hosting.bicep", "intelliman-prod-hosting.json",
            "intelliman-hosting-foundation.bicep", "intelliman-hosting-foundation.json",
            "intelliman-preprocessor-host.bicep", "intelliman-preprocessor-host.json",
            "intelliman-recovery-state.bicep", "intelliman-recovery-state.json",
            "intelliman-notice-control-state.bicep", "intelliman-notice-control-state.json",
            "intelliman-onboarding-catalog.bicep", "intelliman-onboarding-catalog.json" }.Any(name => File.Exists(Path.Combine(destination, name))))
        {
            throw new ArgumentException("Keep existing Direct export artifacts isolated.");
        }

        if (!includeTestHosting && (File.Exists(Path.Combine(destination, "intelliman-hosting.bicep"))
            || File.Exists(Path.Combine(destination, "intelliman-hosting.json"))))
        {
            throw new ArgumentException("This directory contains a TEST hosting template. Export to a separate directory.");
        }

        if (!includeTestFiles && new[] { "intelliman-files", "intelliman-guard" }.Any(name =>
            File.Exists(Path.Combine(destination, name + ".bicep")) || File.Exists(Path.Combine(destination, name + ".json"))))
        {
            throw new ArgumentException("This directory contains a synthetic TEST Files template. Export to a separate directory.");
        }

        if (!includeTestSender && (File.Exists(Path.Combine(destination, "intelliman-sender.bicep"))
            || File.Exists(Path.Combine(destination, "sender.cjs"))
            || File.Exists(Path.Combine(destination, "sender-selection-transfer.cjs"))
            || File.Exists(Path.Combine(destination, "sender-trial.cjs"))
            || File.Exists(Path.Combine(destination, "sender-consent.cjs"))
            || File.Exists(Path.Combine(destination, "sender-direct.cjs"))
            || File.Exists(Path.Combine(destination, "intelliman-senderbus.bicep"))
            || File.Exists(Path.Combine(destination, "intelliman-senderbus.json"))
            || File.Exists(Path.Combine(destination, "intelliman-sender.json"))))
        {
            throw new ArgumentException("This directory contains a TEST sender template. Export to a separate directory.");
        }

        return new(environment, destination, prefix, location, includePreprocessor, includeTestHosting,
            includeTestFiles, includeTestSender, includeDirectState, includeDirectWorker, includeEdgeIdentities, includeDirectAccess,
            includeEdgeFederation, includeProdHosting, includeProdStandby, includeProdPairing, includeTestIssuer,
            IncludeHostingFoundation: includeHostingFoundation, IncludeOnboardingCatalog: includeOnboardingCatalog,
            IncludeEdgeIssuer: includeEdgeIssuer, IncludeNoticeControlState: includeNoticeControlState,
            IncludeRecoveryState: includeRecoveryState, IncludePreprocessorHost: includePreprocessorHost,
            IncludeEdgeTrust: includeEdgeTrust);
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