internal sealed record FixtureManifest(string Account,string Table,Guid Identity)
{
    internal static string TableName(string nonce)=>nonce.Length==16&&nonce.All(char.IsAsciiHexDigitLower)?"im124h"+nonce:throw new InvalidOperationException("Invalid fixture nonce");
    internal static FixtureManifest Parse(string account,string nonce,string identity)
    {
        if(account!="intellimanstdtest"||!Guid.TryParseExact(identity,"D",out var id)||id==Guid.Empty)
            throw new InvalidOperationException("Invalid fixture manifest");
        return new(account,TableName(nonce),id);
    }
}
