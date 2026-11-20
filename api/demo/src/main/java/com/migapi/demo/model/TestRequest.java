package com.migapi.demo.model;

import io.swagger.v3.oas.annotations.media.Schema;

public class TestRequest {

    @Schema(
        description = "Modalità di test, se jwt o file",
        required = true,
        example = "jwt o file"
    )
    private String modalita;

    @Schema(
        description = "Messaggio HTTP Req",
        required = true,
        example = "request"
    )
    private String messaggioHTTPReq;



    @Schema(
        description = "Messaggio HTTP Res",
        required = true,
        example = "response"
    )
    private String messaggioHTTPRes;


    @Schema(
        description = "entita",
        required = true,
        example = "EC o TM"
    )
    private String entita;


    @Schema(
        description = "messaggio",
        required = true,
        example = "non sono sicura"
    )
    private String messaggio;

    public TestRequest() {
    }

    public TestRequest(String modalita, String messaggioHTTPReq, String messaggioHTTPRes, String entita, String messaggio) {
        this.modalita = modalita;
        this.messaggioHTTPReq = messaggioHTTPReq;
        this.messaggioHTTPRes = messaggioHTTPRes;
        this.entita = entita;
        this.messaggio = messaggio;
    }

    public String getModalita() {
        return modalita;
    }

    public void setModalita(String modalita) {
        this.modalita = modalita;
    }

    public String getMessaggioHTTPReq() {
        return messaggioHTTPReq;
    }

    public void setMessaggioHTTPReq(String messaggioHTTPReq) {
        this.messaggioHTTPReq = messaggioHTTPReq;
    }

    public String getMessaggioHTTPRes() {
        return messaggioHTTPRes;
    }

    public void setMessaggioHTTPRes(String messaggioHTTPRes) {
        this.messaggioHTTPRes = messaggioHTTPRes;
    }

    public String getEntita() {
        return entita;
    }

    public void setEntita(String entita) {
        this.modalita = entita;
    }

    public String getMessaggio() {
        return messaggio;
    }

    public void setMessaggio(String messaggio) {
        this.messaggio = messaggio;
    }
}
