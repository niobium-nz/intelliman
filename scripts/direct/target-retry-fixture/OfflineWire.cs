using System.Net;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using Azure.Core.Pipeline;
using Azure.Data.Tables;
using Intelliman.Contracts.Direct;
using Niobium;
using Niobium.Database.StorageTable;

internal sealed class OfflineWire:HttpMessageHandler,IAzureTableClientFactory
{
    private readonly Dictionary<(string,string),(JsonObject Row,string Tag)> rows=[];private int revision;
    private TableServiceClient Client=>new(new Uri("https://retry.fixture.invalid"),new TableSharedKeyCredential("fictional",Convert.ToBase64String(new byte[32])),new TableClientOptions{Transport=new HttpClientTransport(new HttpClient(this,false)),Retry={MaxRetries=0}});
    public TableClient Physical=>Client.GetTableClient(TargetDeliveryRecord.Table);
    public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions,string table,string? partition=null,CancellationToken cancellationToken=default)
    {RetryProof.Check(table==TargetDeliveryRecord.Table&&RetryProof.AllowedPartition(partition)&&permissions.All(p=>p is DatabasePermissions.Query or DatabasePermissions.Add or DatabasePermissions.Update),"offline exact logical scope");return Task.FromResult(Client);}
    private string Tag()=>$"W/\"version-{++revision}\"";
    private static JsonObject Entity((JsonObject Row,string Tag) saved){var data=saved.Row.DeepClone().AsObject();data["odata.etag"]=saved.Tag;data["Timestamp"]="2026-12-25T00:00:00Z";data["Timestamp@odata.type"]="Edm.DateTime";return data;}
    private static HttpResponseMessage Success(string tag){var result=new HttpResponseMessage(HttpStatusCode.NoContent);result.Headers.TryAddWithoutValidation("ETag",tag);return result;}
    private static HttpResponseMessage Error(HttpStatusCode status,string code){var response=new HttpResponseMessage(status){Content=new StringContent("{\"odata.error\":{\"code\":\""+code+"\",\"message\":{\"lang\":\"en-US\",\"value\":\"synthetic\"}}}",null,"application/json")};response.Headers.TryAddWithoutValidation("x-ms-error-code",code);return response;}
    protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
    {
        token.ThrowIfCancellationRequested();RetryProof.Check(request.RequestUri!.Host=="retry.fixture.invalid","offline no network");string path=Uri.UnescapeDataString(request.RequestUri.AbsolutePath);JsonObject? body=request.Content==null?null:JsonNode.Parse(await request.Content.ReadAsStringAsync(token))!.AsObject();
        if(request.Method==HttpMethod.Post){RetryProof.Check(path=="/"+TargetDeliveryRecord.Table,"offline create scope");var key=(body!["PartitionKey"]!.GetValue<string>(),body["RowKey"]!.GetValue<string>());RetryProof.Check(RetryProof.AllowedPartition(key.Item1),"offline partition");if(rows.ContainsKey(key))return Error(HttpStatusCode.Conflict,"EntityAlreadyExists");rows[key]=(body,Tag());return Success(rows[key].Tag);}
        if(request.Method==HttpMethod.Get&&path=="/"+TargetDeliveryRecord.Table+"()")
        {string query=Uri.UnescapeDataString(request.RequestUri.Query);var value=new JsonArray();if(query.Contains("RecoveryEligible",StringComparison.Ordinal)){var dates=Regex.Matches(query,@"datetime'([^']+)'");RetryProof.Check(dates.Count==2,"query cutoff");var cutoff=DateTimeOffset.Parse(dates[0].Groups[1].Value,System.Globalization.CultureInfo.InvariantCulture);RetryProof.Check(cutoff==DateTimeOffset.Parse(dates[1].Groups[1].Value,System.Globalization.CultureInfo.InvariantCulture),"same cutoff");foreach(var r in rows.Where(r=>r.Value.Row["RecoveryEligible"]?.GetValue<bool>()==true&&DateTimeOffset.Parse(r.Value.Row["RecoveryNotBefore"]!.GetValue<string>(),System.Globalization.CultureInfo.InvariantCulture)<=cutoff&&DateTimeOffset.Parse(r.Value.Row["RecoveryUntil"]!.GetValue<string>(),System.Globalization.CultureInfo.InvariantCulture)>cutoff))value.Add(new JsonObject{["PartitionKey"]=r.Key.Item1,["RowKey"]=r.Key.Item2});}else foreach(var row in rows.Values)value.Add(Entity(row));return new(HttpStatusCode.OK){Content=new StringContent(new JsonObject{["value"]=value}.ToJsonString(),null,"application/json")};}
        var match=Regex.Match(path,"^/"+TargetDeliveryRecord.Table+@"\(PartitionKey='([^']+)',RowKey='([^']+)'\)$");RetryProof.Check(match.Success,"offline point scope");var id=(match.Groups[1].Value,match.Groups[2].Value);if(!rows.TryGetValue(id,out var old))return Error(HttpStatusCode.NotFound,"ResourceNotFound");
        if(request.Method==HttpMethod.Get){var response=new HttpResponseMessage(HttpStatusCode.OK){Content=new StringContent(Entity(old).ToJsonString(),null,"application/json")};response.Headers.TryAddWithoutValidation("ETag",old.Tag);return response;}
        RetryProof.Check(request.Method==HttpMethod.Put&&request.Headers.TryGetValues("If-Match",out _),"offline exact conditional update");if(request.Headers.GetValues("If-Match").Single()!=old.Tag)return Error(HttpStatusCode.PreconditionFailed,"UpdateConditionNotSatisfied");rows[id]=(body!,Tag());return Success(rows[id].Tag);
    }
}
