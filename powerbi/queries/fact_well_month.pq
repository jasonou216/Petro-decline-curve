let
    Source = Csv.Document(File.Contents("C:\Users\jason\projects\petro-decline-curves\bi_exports\fact_well_month.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    #"Promoted headers" = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    // Month is "YYYY-MM"; make it the first day of that month
    #"Month to date" = Table.TransformColumns(#"Promoted headers", {{"Month", each Date.FromText(_ & "-01"), type date}}),
    #"Changed column type" = Table.TransformColumnTypes(#"Month to date", {
        {"Battery", type text}, {"WellID", type text}, {"OilM3", type number},
        {"HoursOn", type number}, {"SteamM3", type number}, {"Uptime", type number}
    }, "en-US")
in
    #"Changed column type"
