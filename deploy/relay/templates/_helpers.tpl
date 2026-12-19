{{- define "relay.name" -}}
{{- printf "%s-desk" .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "relay.selector" -}}
app.kubernetes.io/name: relay
app.kubernetes.io/instance: {{ .Release.Name | quote }}
{{- end -}}

{{- define "relay.image" -}}
{{- $repository := required "Provide an image repository" .Values.image.repository -}}
{{- if .Values.image.digest -}}
{{- if not (regexMatch "^sha256:[0-9a-f]{64}$" .Values.image.digest) -}}
{{- fail "Expected a sha256 image digest" -}}
{{- end -}}
{{- printf "%s@%s" $repository .Values.image.digest -}}
{{- else -}}
{{- printf "%s:%s" $repository (required "Provide an image tag" .Values.image.tag) -}}
{{- end -}}
{{- end -}}

{{- define "relay.http" -}}
port: http
httpHeaders:
  - name: Host
    value: localhost
{{- end -}}
