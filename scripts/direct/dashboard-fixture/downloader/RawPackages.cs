using System.Net;
using System.Security.Cryptography;
using System.Text.RegularExpressions;

// Package-free SDK bootstrap; no Azure, provider or app credential handling.
// Reuse bounded HTTP connections, verifying raw bytes before any NuGet expansion.
if (args.Length != 2) throw new ArgumentException("Pass reviewed package manifest and new empty feed directory.");
string manifest = Path.GetFullPath(args[0]), feed = Path.GetFullPath(args[1]);
if (!Directory.Exists(feed) || Directory.EnumerateFileSystemEntries(feed).Any())
    throw new InvalidOperationException("A new empty raw package feed is required.");
List<(byte[] Hash, string Relative, string File)> packages = [];
HashSet<string> names = new(StringComparer.Ordinal);
foreach (string line in File.ReadAllLines(manifest))
{
    Match match = Regex.Match(line, @"\A([0-9a-f]{64})  \./([a-z0-9._-]+/[a-z0-9._-]+/([a-z0-9._-]+\.nupkg))\z",
        RegexOptions.CultureInvariant, TimeSpan.FromSeconds(1));
    if (!match.Success || match.Groups[2].Value.Split('/').Any(p=>p is "." or "..")
        || !names.Add(match.Groups[3].Value))
        throw new InvalidDataException("Malformed or duplicate pinned raw package.");
    packages.Add((Convert.FromHexString(match.Groups[1].Value),match.Groups[2].Value,match.Groups[3].Value));
}
if(packages.Count is <1 or >300) throw new InvalidDataException("Pinned package graph size outside fixture bound.");
using var budget = new CancellationTokenSource(TimeSpan.FromSeconds(360));
using var handler = new SocketsHttpHandler
{
    AllowAutoRedirect=false, MaxConnectionsPerServer=8, ConnectTimeout=TimeSpan.FromSeconds(20),
    PooledConnectionLifetime=TimeSpan.FromMinutes(3), UseCookies=false, Credentials=null
};
using var client = new HttpClient(handler) { Timeout=Timeout.InfiniteTimeSpan,
    DefaultRequestVersion=HttpVersion.Version20, DefaultVersionPolicy=HttpVersionPolicy.RequestVersionOrLower };
await Parallel.ForEachAsync(packages,new ParallelOptions{MaxDegreeOfParallelism=8,CancellationToken=budget.Token},async (package,token)=>
{
    string destination=Path.Combine(feed,package.File), partial=destination+".partial";
    for(int attempt=0;attempt<3;attempt++)
    {
        using var perTry=CancellationTokenSource.CreateLinkedTokenSource(token);
        perTry.CancelAfter(TimeSpan.FromSeconds(55));
        try
        {
            Uri uri=new("https://api.nuget.org/v3-flatcontainer/"+package.Relative);
            using var response=await Fetch(client,uri,perTry.Token);
            response.EnsureSuccessStatusCode();
            const int max=64*1024*1024;
            if(response.Content.Headers.ContentLength is >max)throw new InvalidDataException("Pinned package exceeds fixture bound.");
            await using(var input=await response.Content.ReadAsStreamAsync(perTry.Token))
            await using(var output=new FileStream(partial,FileMode.CreateNew,FileAccess.Write,FileShare.None,128*1024,FileOptions.Asynchronous))
            using(var hash=IncrementalHash.CreateHash(HashAlgorithmName.SHA256))
            {
                byte[] buffer=new byte[128*1024];int total=0,read;
                while((read=await input.ReadAsync(buffer,perTry.Token))!=0)
                {
                    total=checked(total+read);
                    if(total>max)throw new InvalidDataException("Pinned package exceeds fixture bound.");
                    hash.AppendData(buffer,0,read);
                    await output.WriteAsync(buffer.AsMemory(0,read),perTry.Token);
                }
                if(!CryptographicOperations.FixedTimeEquals(hash.GetHashAndReset(),package.Hash))
                    throw new InvalidDataException("Raw package digest mismatch: "+package.File);
                await output.FlushAsync(perTry.Token);
            }
            File.Move(partial,destination,overwrite:false);
            return;
        }
        catch(Exception e) when(attempt<2 && !token.IsCancellationRequested && Retryable(e))
        {
            if(File.Exists(partial))File.Delete(partial);
            await Task.Delay(TimeSpan.FromSeconds(attempt+1),token);
        }
        finally { if(File.Exists(partial))File.Delete(partial); }
    }
});
if(Directory.EnumerateFiles(feed).Count()!=packages.Count) throw new InvalidDataException("Raw package graph incomplete.");
Console.WriteLine($"Fresh official raw package hashes verified: {packages.Count}.");

static bool Retryable(Exception e) => e is OperationCanceledException or IOException
    || e is HttpRequestException h && (h.StatusCode is null or HttpStatusCode.RequestTimeout or HttpStatusCode.TooManyRequests || (int)h.StatusCode>=500);

static async Task<HttpResponseMessage> Fetch(HttpClient client,Uri uri,CancellationToken token)
{
    for(int hop=0;hop<3;hop++)
    {
        if(uri.Scheme!=Uri.UriSchemeHttps || uri.Host is not ("api.nuget.org" or "globalcdn.nuget.org") || !uri.IsDefaultPort
            || !string.IsNullOrEmpty(uri.UserInfo))throw new InvalidDataException("Unexpected package redirect.");
        using var request=new HttpRequestMessage(HttpMethod.Get,uri){Version=HttpVersion.Version20,VersionPolicy=HttpVersionPolicy.RequestVersionOrLower};
        HttpResponseMessage response=await client.SendAsync(request,HttpCompletionOption.ResponseHeadersRead,token);
        if((int)response.StatusCode is >=300 and <400)
        {
            Uri? next=response.Headers.Location;response.Dispose();
            if(next is null)throw new InvalidDataException("Package redirect missing location.");
            uri=next.IsAbsoluteUri?next:new Uri(uri,next);
            continue;
        }
        return response;
    }
    throw new InvalidDataException("Package redirect count exceeded.");
}
