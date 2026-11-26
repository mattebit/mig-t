package com.migapi.demo.model;

import java.util.Map;
import io.swagger.v3.oas.annotations.media.Schema;


public class HttpCaptureOIFBrowser {

    @Schema(
        description = "URL dell'endpoint o dell'entità target",
        type = "string",
        required = true,
        defaultValue = "https://oidc.registry.servizicie.interno.gov.it/.well-known/openid-federation"
    )
    private String url;

    @Schema(
        description = "Metodo HTTP utilizzato per la richiesta",
        type = "string",
        required = true,
        defaultValue = "GET"
    )
    private String method;

    @Schema(
        description = "Mappa degli header inclusi nella richiesta HTTP. L'header 'Host' deve contenere uno dei seguenti valori validi: cie-provider.org:8002, relying-party.org:8001, trust-anchor.org:8000",
        type = "string",
        required = true,
        defaultValue = "{\"Accept\": \"application/json\", \"Host\": \"relying-party.org:8001\"}"
    )
    private Map<String, String> requestHeaders;

    @Schema(
        description = "Codice di stato HTTP restituito nella risposta",
        type = "string",
        required = true,
        defaultValue = "200"
    )
    private int status;

    @Schema(
        description = "Messaggio testuale associato allo stato HTTP della risposta",
        type = "string",
        required = false,
        defaultValue = "OK"
    )
    private String statusText;

    @Schema(
        description = "Mappa degli header restituiti nella risposta HTTP",
        type = "string",
        required = true,
        defaultValue = "{\"Cache-Control\": \"no-cache, no-store, max-age=0, must-revalidate\", \"content-length\": \"5674\", \"Content-Type\": \"application/entity-statement+jwt;charset=UTF-8\", \"expires\": \"0\", \"pragma\": \"no-cache\"}"
    )
    private Map<String, String> responseHeaders;

    @Schema(
        description = "Protocollo selezionato",
        type = "string",
        required = true,
        defaultValue = "OIDC_FEDERATION_1.1"
    )
    private String protocol;

    @Schema(
        description = "EC o TM",
        type = "string",
        required = true,
        defaultValue = "EC"
    )
    private String type;

    @Schema(
        description = "Tipo di entita federata",
        type = "string",
        required = true,
        defaultValue = "Intermediate"
    )
    private String entityFederationType;



    @Schema(
        description = "JWT",
        type = "string",
        required = true,
        defaultValue = "eyJhbGciOiJSUzI1NiIsImtpZCI6Ii......"
    )
    private String body;

    public String getUrl() { return url; }
    public void setUrl(String url) { this.url = url; }

    public String getMethod() { return method; }
    public void setMethod(String method) { this.method = method; }

    public Map<String, String> getRequestHeaders() { return requestHeaders; }
    public void setRequestHeaders(Map<String, String> requestHeaders) { this.requestHeaders = requestHeaders; }

    public int getStatus() { return status; }
    public void setStatus(int status) { this.status = status; }

    public String getStatusText() { return statusText; }
    public void setStatusText(String statusText) { this.statusText = statusText; }

    public Map<String, String> getResponseHeaders() { return responseHeaders; }
    public void setResponseHeaders(Map<String, String> responseHeaders) { this.responseHeaders = responseHeaders; }

    public String getBody() { return body; }
    public void setBody(String body) { this.body = body; }

    public String getProtocol() { return protocol; }
    public void setProtocol(String protocol) { this.protocol = protocol; }

    public String getType() { return type; }
    public void setType(String type) { this.type = type; }

    public String getEntityFederationType() { return entityFederationType; }
    public void setEntityFederationType(String entityFederationType) { this.entityFederationType = entityFederationType; }

}