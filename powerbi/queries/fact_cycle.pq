let
    Source = Csv.Document(File.Contents("C:\Users\jason\projects\petro-decline-curves\bi_exports\fact_cycle.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    #"Promoted headers" = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    // Blank EUR/NPV/IRR etc. (low-confidence cycles) become null, not errors
    #"Blanks to null" = Table.ReplaceValue(#"Promoted headers", "", null, Replacer.ReplaceValue, Table.ColumnNames(#"Promoted headers")),
    #"Changed column type" = Table.TransformColumnTypes(#"Blanks to null", {
        {"WellID", type text}, {"Battery", type text}, {"CycleNumber", Int64.Type},
        {"CycleStart", type date}, {"DurationMonths", Int64.Type}, {"Model", type text},
        {"Qi", type number}, {"Di", type number}, {"B", type number}, {"RSquared", type number},
        {"IsHighConfidence", type logical}, {"LowConfidenceReason", type text},
        {"EUR", type number}, {"NPV", type number}, {"IRR", type number}, {"PaybackMonths", type number},
        {"CycleBasis", type text}, {"SteamM3", type number}, {"SteamSource", type text},
        {"SteamLeadMonths", Int64.Type}, {"SteamCost", type number}, {"CycleOilM3", type number},
        {"CycleSOR", type number}
    }, "en-US")
in
    #"Changed column type"
