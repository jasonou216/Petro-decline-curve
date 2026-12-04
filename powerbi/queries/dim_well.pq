let
    Source = Csv.Document(File.Contents("C:\Users\jason\projects\petro-decline-curves\bi_exports\dim_well.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    #"Promoted headers" = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    #"Changed column type" = Table.TransformColumnTypes(#"Promoted headers", {
        {"WellID", type text}, {"Battery", type text}, {"TotalCycles", Int64.Type},
        {"TotalHighConfidenceCycles", Int64.Type}, {"NewInWindow", type logical},
        {"IsRedrill", type logical}, {"SteamedInWindow", type logical}
    }, "en-US")
in
    #"Changed column type"
