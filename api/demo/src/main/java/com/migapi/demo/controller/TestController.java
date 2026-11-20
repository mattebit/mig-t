package com.migapi.demo.controller;

import org.springframework.web.bind.annotation.*;
import org.springframework.web.bind.annotation.RequestMethod;
import org.springframework.web.bind.annotation.ResponseBody;
import com.migapi.demo.service.TestService;
import org.springframework.beans.factory.annotation.Autowired;
import com.migapi.demo.model.*;
import org.springframework.http.*;
import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.responses.*;   
import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Base64;
import java.util.List;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import com.migapi.demo.model.*;
import io.swagger.v3.oas.annotations.responses.ApiResponse;
import io.swagger.v3.oas.annotations.media.Content;
import io.swagger.v3.oas.annotations.media.Schema;
import io.swagger.v3.oas.annotations.media.ArraySchema;
import io.swagger.v3.oas.annotations.media.ExampleObject;


@RestController
@RequestMapping("/api/tests")
public class TestController{

    @Autowired
    private TestService testService;

    private static final Logger log = LoggerFactory.getLogger(TestService.class);

   @Operation(
        summary = "Select Protocol", 
        description = ""
    )
   @ApiResponse(
         responseCode = "200",
    description = "Lista di protocolli disponibili da testare (e.g. OIDC FEDERATION 1.1, OIDC FEDERATION ITALIAN PROFILE)",
    content = @Content(
        mediaType = "application/json",
        array = @ArraySchema(
            schema = @Schema(type = "string")
        ),
        examples = @ExampleObject(
            value = """
                [
                    "OIDC FEDERATION 1.1",
                    "OIDC FEDERATION ITALIAN PROFILE"
                ]
                """
        )
    )
    )
    @GetMapping(value = "/selectprotocol")
    public ResponseEntity<List<String>> selectProtocol() {
        List<String> folders = testService.getTestFolderNames(); 
        return ResponseEntity.ok(folders);
    }
    

    @Operation(
        summary = "Receive and return information from OPENIDFEDERATION", 
        description = ""
    )
    @PostMapping(value = "/openidfederationbrowser")
    public ResponseEntity<TestResultResponse> ingest(@RequestBody HttpCaptureOIFBrowser capture) {
        log.info("=== Richiesta ricevuta su /api/trustchain/ingest ===");
        log.info("URL: {}", capture.getUrl());
        log.info("Method: {}", capture.getMethod());
        log.info("Status: {}", capture.getStatus());
        log.info("StatusText: {}", capture.getStatusText());
        log.info("RequestHeaders: {}", capture.getRequestHeaders());
        log.info("ResponseHeaders: {}", capture.getResponseHeaders());
        log.info("Body length: {}", capture.getBody() != null ? capture.getBody().length() : 0);
        log.info("Body (primi 100 char): {}", 
            capture.getBody() != null 
                ? capture.getBody().substring(0, Math.min(100, capture.getBody().length())) 
                : "null");
        
        TestResultResponse response = testService.test("jwt", capture, null, null, null); 

        return ResponseEntity.ok(response);
        }
    
}