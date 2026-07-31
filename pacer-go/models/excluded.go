package modelsimport "encoding/json"type ExcludedWeeks []intfunc(e *ExcludedWeeks)Contains(week int)bool{for_,w:=range*e {if w== week{return true};continue}return false }
