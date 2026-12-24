using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text;
using System.Text.Json;
using Azure.Core.Pipeline;
using Azure.Data.Tables;
using Intelliman.Server.Recovery;
using Niobium;
using Niobium.Database.StorageTable;

// Actual SDK transport fixture. The sole HttpClient handler implements only
// this test's non-network table operations; no DNS or provider can run.
internal sealed class OfflineWire:HttpMessageHandler,IAzureTableClientFactory
{
    private sealed record Saved(Dictionary<string,JsonElement> Payload,int Version);
    private readonly Dictionary<string,Saved> rows=[];
    private TableServiceClient Client=>new(new Uri("https://notice.fixture.invalid"),new TableSharedKeyCredential("fictional",Convert.ToBase64String(new byte[32])),
        new TableClientOptions{Transport=new HttpClientTransport(new HttpClient(this,false)),Retry={MaxRetries=0}});
    public TableClient Physical=>Client.GetTableClient(TableSessionNoticeStore.Table);
    public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions,string table,string? partition=null,CancellationToken cancellationToken=default)
    {Program.Check(table==TableSessionNoticeStore.Table&&partition==Program.Partition&&permissions.All(p=>p is DatabasePermissions.Query or DatabasePermissions.Add or DatabasePermissions.Update),"offline exact scope");return Task.FromResult(Client);}
    private static string Tag(Saved saved)=>"W/\"version-"+saved.Version+"\"";
    private static Dictionary<string,JsonElement> Parse(string body)=>JsonSerializer.Deserialize<Dictionary<string,JsonElement>>(body)!;
    private static string Value(Dictionary<string,JsonElement> body,string key)=>body[key].GetString()!;
    private void Put(Dictionary<string,JsonElement> body,int version){Program.Check(Value(body,"PartitionKey")==Program.Partition,"offline exact partition");rows[Value(body,"RowKey")]=new(body,version);}
    private static Dictionary<string,object> Entity(Saved saved){var values=saved.Payload.ToDictionary(x=>x.Key,x=>(object)x.Value);values["odata.etag"]=Tag(saved);return values;}
    protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
    {
        token.ThrowIfCancellationRequested();Program.Check(request.RequestUri!.Host=="notice.fixture.invalid","offline host");string path=Uri.UnescapeDataString(request.RequestUri.AbsolutePath);
        if(request.Method==HttpMethod.Get)
        {
            if(path.Contains("RowKey=",StringComparison.Ordinal))
            {string row=path.Split("RowKey='",StringSplitOptions.None)[1].Split('\'')[0];if(!rows.TryGetValue(row,out var saved))return new(HttpStatusCode.NotFound);var response=new HttpResponseMessage(HttpStatusCode.OK){Content=JsonContent.Create(Entity(saved))};response.Headers.ETag=EntityTagHeaderValue.Parse(Tag(saved));return response;}
            string query=Uri.UnescapeDataString(request.RequestUri.Query);
            if(query.Contains("RecoveryActive",StringComparison.Ordinal))
            {Program.Check(query.Contains(Program.Partition,StringComparison.Ordinal)&&query.Contains("DueUtc",StringComparison.Ordinal),"offline scoped due query");var due=rows.Where(r=>r.Key.StartsWith("notice-",StringComparison.Ordinal)&&r.Value.Payload["RecoveryActive"].GetBoolean()).Select(r=>new Dictionary<string,string>{["PartitionKey"]=Program.Partition,["RowKey"]=r.Key}).ToArray();return new(HttpStatusCode.OK){Content=JsonContent.Create(new{value=due})};}
            return new(HttpStatusCode.OK){Content=JsonContent.Create(new{value=rows.Values.Select(Entity).ToArray()})};
        }
        string body=await request.Content!.ReadAsStringAsync(token);
        if(path.EndsWith("/$batch",StringComparison.Ordinal))
        {
            var items=body.Split('\n').Select(l=>l.Trim()).Where(l=>l.StartsWith('{')).Select(Parse).ToArray();
            Program.Check(request.Method==HttpMethod.Post&&items.Length==2&&Value(items[0],"RowKey")=="monitor"&&body.Contains(Tag(rows["monitor"]),StringComparison.Ordinal)&&!rows.ContainsKey(Value(items[1],"RowKey")),"offline exact transaction");
            Put(items[0],rows["monitor"].Version+1);Put(items[1],1);
            string response="--batchresponse\r\nContent-Type: multipart/mixed; boundary=changesetresponse\r\n\r\n";
            for(int i=0;i<items.Length;i++) response+="--changesetresponse\r\nContent-Type: application/http\r\nContent-Transfer-Encoding: binary\r\nContent-ID: "+i+"\r\n\r\nHTTP/1.1 204 No Content\r\nETag: W/\"fictional\"\r\n\r\n";
            response+="--changesetresponse--\r\n--batchresponse--\r\n";var result=new HttpResponseMessage(HttpStatusCode.Accepted){Content=new StringContent(response,Encoding.ASCII)};result.Content.Headers.ContentType=MediaTypeHeaderValue.Parse("multipart/mixed; boundary=batchresponse");return result;
        }
        var input=Parse(body);string key=Value(input,"RowKey");
        if(request.Method==HttpMethod.Post){Program.Check(!rows.ContainsKey(key),"offline create only");Put(input,1);return new(HttpStatusCode.NoContent);}
        Program.Check(request.Method==HttpMethod.Put&&request.Headers.IfMatch.Single().ToString()==Tag(rows[key]),"offline ETag compare");Put(input,rows[key].Version+1);return new(HttpStatusCode.NoContent);
    }
}
