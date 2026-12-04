let
    Source = Csv.Document(File.Contents("C:\Users\jason\projects\petro-decline-curves\bi_exports\dim_battery.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    #"Promoted headers" = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    #"Changed column type" = Table.TransformColumnTypes(#"Promoted headers", {
        {"Battery", type text}, {"Operator", type text}, {"TotalWells", Int64.Type},
        {"AvgCyclesPerWell", type number}, {"AvgHighConfidenceCyclesPerWell", type number}
    }, "en-US")
in
    #"Changed column type"
