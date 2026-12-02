<%@ Language="VBScript" CodePage="65001" %>
<%
Option Explicit
%>
<!--#include virtual="/dgx/inc/db.asp"-->
<%
Response.Buffer = True
Response.ContentType = "application/json"
Response.Charset = "utf-8"
Response.CodePage = 65001
Response.CacheControl = "no-cache"

Dim cid, startDate, endDate, conn, cmd, rs, sql, json, firstItem
Dim fieldNames, i, value, errNumber, errDescription, rowCount, fieldName

Function JsonEscape(ByVal v)
    Dim s
    If IsNull(v) Or IsEmpty(v) Then
        s = ""
    Else
        s = CStr(v)
    End If
    s = Replace(s, "\", "\\")
    s = Replace(s, Chr(34), "\" & Chr(34))
    s = Replace(s, vbCr, "\r")
    s = Replace(s, vbLf, "\n")
    s = Replace(s, vbTab, "\t")
    JsonEscape = s
End Function

Function ValidDate(ByVal s)
    Dim y, m, d, dt
    ValidDate = False
    If Len(s) <> 10 Then Exit Function
    If Mid(s, 5, 1) <> "-" Or Mid(s, 8, 1) <> "-" Then Exit Function
    If Not IsNumeric(Left(s, 4) & Mid(s, 6, 2) & Right(s, 2)) Then Exit Function
    On Error Resume Next
    y = CInt(Left(s, 4))
    m = CInt(Mid(s, 6, 2))
    d = CInt(Right(s, 2))
    If Err.Number = 0 And y >= 1753 And y <= 9999 And m >= 1 And m <= 12 And d >= 1 And d <= 31 Then
        dt = DateSerial(y, m, d)
        If Err.Number = 0 Then ValidDate = (Year(dt) = y And Month(dt) = m And Day(dt) = d)
    End If
    Err.Clear
    On Error GoTo 0
End Function

Sub Fail(ByVal statusText, ByVal message)
    Response.Status = statusText
    Response.Write "{""success"":false,""items"":[],""message"":""" & JsonEscape(message) & """}"
    Response.End
End Sub

cid = Trim(Request.QueryString("cid"))
startDate = Trim(Request.QueryString("start_date"))
endDate = Trim(Request.QueryString("end_date"))

If Len(cid) = 0 Or Len(cid) > 50 Then Fail "400 Bad Request", "Invalid cid"
If Not ValidDate(startDate) Or Not ValidDate(endDate) Then Fail "400 Bad Request", "Invalid date format (YYYY-MM-DD)"
If startDate > endDate Then Fail "400 Bad Request", "Invalid date range"

Set conn = GetMssqlConnection()
If conn Is Nothing Then Fail "500 Internal Server Error", "MSSQL connection failed"

' 날짜를 ISO 문자열로 반환해 Python에서 일자/시간을 안정적으로 분리한다.
' start_date를 포함한 모든 응답 필드를 컬럼명으로 읽어 순서가 밀리지 않도록 한다.
sql = "SELECT CONVERT(VARCHAR(19), start_date, 120) AS start_date, rid, cid, ivr, agent_id, agent_name, peer, DATEDIFF(SECOND, ISNULL(ans_date, start_date), end_date) AS call_duration, uuid, record_file, record_file_seperate, record_file_separate FROM cti_call_logs WHERE cid = ? AND start_date >= ? AND start_date < DATEADD(DAY, 1, CAST(? AS DATE)) ORDER BY start_date ASC"

Set cmd = Server.CreateObject("ADODB.Command")
Set cmd.ActiveConnection = conn
cmd.CommandType = 1
cmd.CommandText = sql
cmd.CommandTimeout = 30
cmd.Parameters.Append cmd.CreateParameter("p_cid", 202, 1, 50, cid)
cmd.Parameters.Append cmd.CreateParameter("p_start", 200, 1, 10, startDate)
cmd.Parameters.Append cmd.CreateParameter("p_end", 200, 1, 10, endDate)

On Error Resume Next
Set rs = cmd.Execute
errNumber = Err.Number
errDescription = Err.Description
Err.Clear
On Error GoTo 0
If errNumber <> 0 Then
    If conn.State = 1 Then conn.Close
    Set conn = Nothing
    Fail "500 Internal Server Error", "MSSQL query failed"
End If
If rs Is Nothing Then
    If conn.State = 1 Then conn.Close
    Set conn = Nothing
    Fail "500 Internal Server Error", "Recordset unavailable"
End If

fieldNames = Array("start_date", "rid", "cid", "ivr", "agent_id", "agent_name", "peer", "call_duration", "uuid", "record_file", "record_file_seperate", "record_file_separate")
json = "{""success"":true,""items"":["
firstItem = True
rowCount = 0
On Error Resume Next
Do Until rs.EOF
    If Not firstItem Then json = json & ","
    json = json & "{"
    For i = 0 To UBound(fieldNames)
        If i > 0 Then json = json & ","
        fieldName = fieldNames(i)
        value = rs.Fields(fieldName).Value
        If Err.Number <> 0 Then Exit For
        If IsNull(value) Then
            json = json & """" & fieldName & """:null"
        ElseIf fieldName = "call_duration" Then
            json = json & """" & fieldName & """:" & CLng(value)
        Else
            json = json & """" & fieldName & """:""" & JsonEscape(value) & """"
        End If
        If Err.Number <> 0 Then Exit For
    Next
    If Err.Number <> 0 Then Exit Do
    json = json & "}"
    firstItem = False
    rowCount = rowCount + 1
    rs.MoveNext
    If Err.Number <> 0 Then Exit Do
Loop
errNumber = Err.Number
errDescription = Err.Description
Err.Clear
On Error GoTo 0

rs.Close
Set rs = Nothing
conn.Close
Set conn = Nothing
Set cmd = Nothing
If errNumber <> 0 Then Fail "500 Internal Server Error", "JSON serialization failed"
Response.Write json & "],""count"":" & rowCount & "}"
%>
