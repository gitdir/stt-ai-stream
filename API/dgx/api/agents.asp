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

Dim conn, rs, sql, json, firstItem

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

Set conn = GetOracleConnection()

If conn Is Nothing Then
	Response.Status = "500 Internal Server Error"
	Response.Write "{""success"":false,""items"":[],""message"":""DB connection failed""}"
	Response.End
End If

sql = "SELECT COIDNO, NAME, DEPTCODE FROM HANU.TBL_MP_BASIC WHERE WORKINGTYPE='재직' AND DEPTCODE=9210 ORDER BY NAME"

On Error Resume Next
Set rs = conn.Execute(sql)

If Err.Number <> 0 Then
	Err.Clear

	Response.Status = "500 Internal Server Error"
	Response.Write "{""success"":false,""items"":[],""message"":""Query failed""}"

	conn.Close
	Set conn = Nothing
	Response.End
End If
On Error GoTo 0

json = "{""success"":true,""items"":["
firstItem = True

Do Until rs.EOF

If Not firstItem Then json = json & ","

	json = json & "{"
	json = json & """coidno"":""" & JsonEscape(rs("COIDNO").Value) & ""","
	json = json & """name"":""" & JsonEscape(rs("NAME").Value) & ""","
	json = json & """deptcode"":""" & JsonEscape(rs("DEPTCODE").Value) & """"
	json = json & "}"

	firstItem = False
	rs.MoveNext
Loop

json = json & "]}"

rs.Close
Set rs = Nothing

conn.Close
Set conn = Nothing

Response.Write json
%>
