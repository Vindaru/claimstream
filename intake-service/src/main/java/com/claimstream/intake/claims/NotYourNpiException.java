package com.claimstream.intake.claims;

/** 403: a provider tried to submit a claim under another provider's NPI. */
public class NotYourNpiException extends RuntimeException {

    public NotYourNpiException() {
        super("providerNpi must be the NPI you are signed in with");
    }
}
