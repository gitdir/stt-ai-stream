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

Dim dateType, startDate, endDate, loginid, keyword, dateColumn
Dim conn, rs, cmd, sql, json, firstItem, fieldNames, i, fieldValue
Dim errNumber, errDescription, keywordPattern, keywordColumns, columnName

Function JsonEscape(ByVal value)
    Dim s
    If IsNull(value) Or IsEmpty(value) Then
        s = ""
    Else
        s = CStr(value)
    End If
    s = Replace(s, "\", "\\")
    s = Replace(s, Chr(34), "\" & Chr(34))
    s = Replace(s, vbCr, "\r")
    s = Replace(s, vbLf, "\n")
    s = Replace(s, vbTab, "\t")
    JsonEscape = s
End Function

Function IsEightDigits(ByVal s)
    Dim j, ch
    IsEightDigits = False
    If Len(s) <> 8 Then Exit Function
    For j = 1 To 8
        ch = Mid(s, j, 1)
        If ch < "0" Or ch > "9" Then Exit Function
    Next
    IsEightDigits = True
End Function

Function IsValidDate(ByVal s)
    Dim y, m, d, dt
    IsValidDate = False
    If Not IsEightDigits(s) Then Exit Function
    y = CInt(Left(s, 4))
    m = CInt(Mid(s, 5, 2))
    d = CInt(Right(s, 2))
    If y < 1900 Or m < 1 Or m > 12 Or d < 1 Or d > 31 Then Exit Function
    On Error Resume Next
    dt = DateSerial(y, m, d)
    If Err.Number = 0 Then
        IsValidDate = (Year(dt) = y And Month(dt) = m And Day(dt) = d)
    End If
    Err.Clear
    On Error GoTo 0
End Function

Function IsValidLoginid(ByVal s)
    Dim j, ch
    IsValidLoginid = False
    If Len(s) > 32 Then Exit Function
    For j = 1 To Len(s)
        ch = Mid(s, j, 1)
        If Not ((ch >= "0" And ch <= "9") Or (ch >= "A" And ch <= "Z") Or (ch >= "a" And ch <= "z") Or ch = "_" Or ch = "-") Then Exit Function
    Next
    IsValidLoginid = True
End Function

Function EscapeLike(ByVal s)
    s = Replace(s, "\", "\\")
    s = Replace(s, "%", "\%")
    s = Replace(s, "_", "\_")
    EscapeLike = s
End Function

Sub Fail(ByVal statusText, ByVal message)
    Response.Status = statusText
    Response.Write "{""success"":false,""items"":[],""message"":""" & JsonEscape(message) & """}"
    Response.End
End Sub

dateType = Trim(Request.QueryString("date_type"))
startDate = Trim(Request.QueryString("start_date"))
endDate = Trim(Request.QueryString("end_date"))
loginid = Trim(Request.QueryString("loginid"))
keyword = Trim(Request.QueryString("keyword"))

Select Case dateType
    Case "reg_date"
        dateColumn = "A.RCV_DATETIME"
    Case "proc_date"
        dateColumn = "A.DTIME"
    Case Else
        Fail "400 Bad Request", "Invalid date_type"
End Select

If Not IsValidDate(startDate) Or Not IsValidDate(endDate) Then
    Fail "400 Bad Request", "Invalid date format (YYYYMMDD)"
End If
If startDate > endDate Then Fail "400 Bad Request", "Invalid date range"
If Not IsValidLoginid(loginid) Then Fail "400 Bad Request", "Invalid loginid"
If Len(keyword) > 100 Then Fail "400 Bad Request", "Keyword too long (max 100 characters)"

Set conn = GetOracleConnection()
If conn Is Nothing Then Fail "500 Internal Server Error", "DB connection failed"

' Oracle 8i: ANSI JOIN 대신 (+) 외부 조인을 사용한다.
sql = "SELECT " & _
      "A.UCID, A.CU_CODE, B.CUSTNAME AS CUSTOMER_NAME, A.ANI, " & _
      "A.RCV_DATETIME, A.DTIME, A.DNIS, A.CALLBACK_STATUS, " & _
      "A.CALLBACK_DESC, A.CALLBACK_DESC_T, " & _
      "A.LOGINID_R, C.NAME AS LOGINID_R_NAME, " & _
      "A.LOGINID, D.NAME AS LOGINID_NAME, " & _
      "A.LOGINID_T, E.NAME AS LOGINID_T_NAME " & _
      "FROM HANU.TBL_SN_CALLBACK_KT A, " & _
      "HANU.TBL_SN_CUST B, " & _
      "HANU.TBL_MP_BASIC C, " & _
      "HANU.TBL_MP_BASIC D, " & _
      "HANU.TBL_MP_BASIC E " & _
      "WHERE A.CU_CODE = B.CUSTCODE(+) " & _
      "AND A.LOGINID_R = C.COIDNO(+) " & _
      "AND A.LOGINID = D.COIDNO(+) " & _
      "AND A.LOGINID_T = E.COIDNO(+) " & _
      "AND SUBSTR(" & dateColumn & ", 1, 8) >= ? " & _
      "AND SUBSTR(" & dateColumn & ", 1, 8) <= ? " & _
      "AND A.DNIS IN ('콜백', '콜이관', '포기호') "

If Len(loginid) > 0 Then sql = sql & "AND A.LOGINID = ? "

' 상담원은 이름과 직원코드 모두 검색한다. 기존 외부 조인 조건은 변경하지 않는다.
keywordColumns = Array( _
    "A.CU_CODE", "B.CUSTNAME", "A.ANI", _
    "A.CALLBACK_DESC", "A.CALLBACK_DESC_T", _
    "A.LOGINID_R", "C.NAME", _
    "A.LOGINID", "D.NAME", _
    "A.LOGINID_T", "E.NAME" _
)

If Len(keyword) > 0 Then
    sql = sql & "AND ("
    For i = 0 To UBound(keywordColumns)
        If i > 0 Then sql = sql & " OR "
        columnName = keywordColumns(i)
        sql = sql & "UPPER(" & columnName & ") LIKE UPPER(?) ESCAPE '\'"
    Next
    sql = sql & ") "
End If
sql = sql & "ORDER BY " & dateColumn & " DESC"

' ADO Command: ? 자리표시자 순서대로 바인딩한다.
' adCmdText=1, adVarChar=200, adVarWChar=202, adParamInput=1
Set cmd = Server.CreateObject("ADODB.Command")
Set cmd.ActiveConnection = conn
cmd.CommandType = 1
cmd.CommandText = sql
cmd.Parameters.Append cmd.CreateParameter("p_start", 200, 1, 8, startDate)
cmd.Parameters.Append cmd.CreateParameter("p_end", 200, 1, 8, endDate)
If Len(loginid) > 0 Then
    cmd.Parameters.Append cmd.CreateParameter("p_loginid", 200, 1, 32, loginid)
End If
If Len(keyword) > 0 Then
    keywordPattern = "%" & EscapeLike(keyword) & "%"
    For i = 0 To UBound(keywordColumns)
        cmd.Parameters.Append cmd.CreateParameter("p_keyword_" & CStr(i), 202, 1, 210, keywordPattern)
    Next
End If

On Error Resume Next
Set rs = cmd.Execute
errNumber = Err.Number
errDescription = Err.Description
Err.Clear
On Error GoTo 0
If errNumber <> 0 Then
    If conn.State = 1 Then conn.Close
    Set conn = Nothing
    Fail "500 Internal Server Error", "Query failed: " & errDescription
End If
If rs Is Nothing Then
    If conn.State = 1 Then conn.Close
    Set conn = Nothing
    Fail "500 Internal Server Error", "Recordset unavailable"
End If

fieldNames = Array( _
    "ucid", "cu_code", "customer_name", "ani", "rcv_datetime", _
    "dtime", "dnis", "callback_status", "callback_desc", "callback_desc_t", _
    "loginid_r", "loginid_r_name", "loginid", "loginid_name", _
    "loginid_t", "loginid_t_name" _
)

json = "{""success"":true,""items"":["
firstItem = True
On Error Resume Next
Do Until rs.EOF
    If Not firstItem Then json = json & ","
    json = json & "{"
    For i = 0 To UBound(fieldNames)
        If i > 0 Then json = json & ","
        fieldValue = rs(i).Value
        json = json & """" & fieldNames(i) & """:""" & JsonEscape(fieldValue) & """"
        If Err.Number <> 0 Then Exit For
    Next
    If Err.Number <> 0 Then Exit Do
    json = json & "}"
    firstItem = False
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

json = json & "]}"
Response.Write json
%>
